"""Load a CSV from the Budgeting 101 app's "Export to SQL" button into its own database.

The export has the same first four columns as the bank files in data/raw (Date, Description,
Amount, Balance) plus a Category column holding the category chosen in the app. This script
builds a fresh database, swaps the bank-text matching rules for the app's categories
(sql/app_export/, decision D27), then loads the rows through the SAME validation, quarantine
and deduplication steps as every other file (scripts/load_db.load_file). Every check and
analysis query then runs on it unchanged.

Run:  python -m scripts.load_app_export budgeting101_sql.csv [--db outputs/app.db]
Then: python -m scripts.run_checks  --db outputs/app.db
      python -m scripts.run_queries --db outputs/app.db
"""
from __future__ import annotations

import argparse
import csv
import shutil
from pathlib import Path

from scripts import common, load_db

HEADER = ["Date", "Description", "Amount", "Balance", "Category"]
ACCOUNT = "budgeting101_app"            # must match sql/app_export/01_reset_reference.sql
DEFAULT_DB = common.OUT_DIR / "app.db"


def read_export(path: Path) -> list[list[str]]:
    """The data rows of an export, after checking its header and column count."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        lines = list(csv.reader(fh))
    if not lines or [c.strip() for c in lines[0]] != HEADER:
        raise SystemExit(f"{path.name} is not a Budgeting 101 export: the first line should be "
                         f"{','.join(HEADER)}.")
    body = []
    for line_no, row in enumerate(lines[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(HEADER):
            raise SystemExit(f"Line {line_no} has {len(row)} columns; an export has {len(HEADER)}.")
        body.append([cell.strip() for cell in row])
    return body


def categories_from(body: list[list[str]]) -> tuple[dict[str, str], dict[str, str]]:
    """Work out each category's kind and each description's category.

    Kind comes from the sign: money in (positive) is income, money out is expense. A category
    with both signs, or a description in two categories, cannot be stored in this schema
    (a merchant has exactly one category, D06), so it stops the load with a clear message
    instead of guessing. The app's export never produces either.
    """
    kinds: dict[str, str] = {}
    category_of: dict[str, str] = {}
    seen_as: dict[str, str] = {}                     # lower-cased description -> description
    for _date, desc, amount, _balance, cat in body:
        if not desc or not cat or not amount:
            continue                                 # the loader quarantines or leaves it Unmapped
        if "%" in desc or "_" in desc:
            raise SystemExit(f"'{desc}' contains % or _, which SQL LIKE treats as wildcards. "
                             "Export again from the app, which replaces them.")
        kind = "expense" if amount.startswith("-") else "income"
        if kinds.setdefault(cat, kind) != kind:
            raise SystemExit(f"Category '{cat}' has both money in and money out. Give income its own category.")
        key = desc.lower()                           # SQL LIKE compares ASCII letters without case
        first = seen_as.setdefault(key, desc)
        if category_of.setdefault(first, cat) != cat:
            raise SystemExit(f"'{desc}' appears in two categories ('{category_of[first]}' and '{cat}'). "
                             "A merchant can only have one category.")
    return kinds, category_of


def prepare(con, kinds: dict[str, str], category_of: dict[str, str]) -> None:
    """Replace the seed reference data with the app's categories and exact-match rules."""
    with con:
        common.run_script(con, "app_export", "01_reset_reference.sql")
        for name, kind in sorted(kinds.items()):
            con.execute(common.read_sql("app_export", "02_add_category.sql"), {"name": name, "kind": kind})
        for desc, cat in sorted(category_of.items()):
            con.execute(common.read_sql("app_export", "03_add_merchant.sql"), {"description": desc, "category": cat})
            con.execute(common.read_sql("app_export", "04_add_rule.sql"), {"description": desc})


def load(export: Path, db: Path) -> dict:
    """Build `db` from scratch from one export. Returns the loader's row counts plus category count."""
    if db.resolve() == common.DB_PATH.resolve():
        raise SystemExit(f"{db} holds the synthetic dataset. Use another --db, such as outputs/app.db.")
    body = read_export(export)
    kinds, category_of = categories_from(body)
    if db.exists():
        db.unlink()                                  # always a fresh build, so a re-run is idempotent (D14)
    con = common.connect(db)
    common.build_schema(con)
    prepare(con, kinds, category_of)
    # load_db.load_file names the account after the file, so load a copy with the account's name.
    staged = db.parent / "app_export" / f"{ACCOUNT}.csv"
    staged.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(export, staged)
    summary = load_db.load_file(con, staged)
    summary["categories"] = len(kinds)
    con.close()
    return summary


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("export", help="the CSV saved by the app's Export to SQL button")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="database to create (replaced if it exists)")
    args = ap.parse_args(argv)
    export = Path(args.export)
    if not export.is_file():
        raise SystemExit(f"No file at {export}.")
    db = Path(args.db)
    s = load(export, db)
    print(f"{export.name}: read {s['read']}, rejected {s['rejected']}, duplicates skipped "
          f"{s['duplicates_skipped']}, loaded {s['loaded']}, categories {s['categories']}.")
    print(f"Database: {db}\nNext: python -m scripts.run_checks --db {db}\n"
          f"      python -m scripts.run_queries --db {db}")
    return s


if __name__ == "__main__":
    main()
