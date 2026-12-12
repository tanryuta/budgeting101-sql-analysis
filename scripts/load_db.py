"""Build the SQLite database from the raw CSV exports.

Pipeline (each step is a separate, readable SQL file; see docs/DECISIONS.md):
    CSV --(python, as TEXT)--> stg_transactions
        --(sql/load/01_quarantine.sql)--> rejected_rows      (bad rows + reason)
        --(sql/load/02_transactions.sql)--> transactions     (typed, mapped, deduplicated)

Python only moves bytes. Every decision about what is valid, which merchant a
row belongs to, and what counts as a duplicate is made in SQL.

Run:  python -m scripts.load_db [--db outputs/budget.db] [--reset]
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
from pathlib import Path

from scripts import common


def account_id_for(con: sqlite3.Connection, csv_path: Path) -> int:
    """The file name is the account name: chequing.csv -> account 'chequing'."""
    row = con.execute("SELECT account_id FROM accounts WHERE name = ?", (csv_path.stem,)).fetchone()
    if row is None:
        raise SystemExit(f"No account named '{csv_path.stem}' for file {csv_path.name}. "
                         "Add it to sql/seed/reference_data.sql.")
    return row["account_id"]


def read_rows(csv_path: Path):
    """Yield (source_row, date, description, amount, balance) as raw strings."""
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        next(reader, None)                         # header
        n = 0
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue                           # skip blank lines
            n += 1
            row = (row + [None] * 4)[:4]           # tolerate short rows
            yield (n, *row)


def load_file(con: sqlite3.Connection, csv_path: Path) -> dict:
    """Reload one file inside a single transaction (all-or-nothing, and cheap: D16)."""
    account_id = account_id_for(con, csv_path)
    name = csv_path.name
    params = {"file_name": name}
    with con:                                       # BEGIN ... COMMIT / ROLLBACK
        # Full refresh of this file's rows makes re-running a load idempotent (D14).
        con.execute("DELETE FROM transactions  WHERE source_file = ?", (name,))
        con.execute("DELETE FROM rejected_rows WHERE file_name   = ?", (name,))
        con.execute("DELETE FROM stg_transactions WHERE file_name = ?", (name,))
        con.executemany(
            "INSERT INTO stg_transactions (account_id, file_name, source_row, txn_date_raw,"
            " description_raw, amount_raw, balance_raw) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(account_id, name, *row) for row in read_rows(csv_path)],
        )
        con.execute(common.read_sql("load", "01_quarantine.sql"), params)
        con.execute(common.read_sql("load", "02_transactions.sql"), params)
    q = lambda sql: con.execute(sql, params).fetchone()[0]
    read = q("SELECT COUNT(*) FROM stg_transactions WHERE file_name = :file_name")
    rejected = q("SELECT COUNT(*) FROM rejected_rows WHERE file_name = :file_name")
    loaded = q("SELECT COUNT(*) FROM transactions WHERE source_file = :file_name")
    return {"file": name, "read": read, "rejected": rejected, "loaded": loaded,
            "duplicates_skipped": read - rejected - loaded}


def main(argv=None) -> list[dict]:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=str(common.DB_PATH))
    ap.add_argument("--raw", default=str(common.RAW_DIR), help="folder containing the CSV exports")
    ap.add_argument("--reset", action="store_true", help="delete the database first")
    args = ap.parse_args(argv)

    db = Path(args.db)
    if args.reset and db.exists():
        db.unlink()
    con = common.connect(db)
    common.build_schema(con)
    files = sorted(Path(args.raw).glob("*.csv"))
    if not files:
        raise SystemExit(f"No CSV files in {args.raw}. Run: python -m scripts.generate_data")
    summary = [load_file(con, f) for f in files]
    print(f"{'file':<18}{'read':>7}{'rejected':>10}{'duplicates':>12}{'loaded':>8}")
    for s in summary:
        print(f"{s['file']:<18}{s['read']:>7}{s['rejected']:>10}{s['duplicates_skipped']:>12}{s['loaded']:>8}")
    con.close()
    return summary


if __name__ == "__main__":
    main()
