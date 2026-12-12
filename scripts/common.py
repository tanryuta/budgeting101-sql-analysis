"""Shared helpers: project paths, database connection and SQL file loading.

Design notes (see docs/DECISIONS.md):
  * Foreign keys are OFF by default in SQLite and the setting is per connection,
    so every connection in this project goes through `connect()`, which turns
    them on (decision D07).
  * SQL lives in .sql files, not in Python strings, so it can be read, reviewed
    and run on its own (decision D01).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "sql"
RAW_DIR = ROOT / "data" / "raw"
GROUND_TRUTH = ROOT / "data" / "ground_truth.csv"
META_PATH = ROOT / "data" / "ground_truth_meta.json"
OUT_DIR = ROOT / "outputs"
DB_PATH = OUT_DIR / "budget.db"
RESULTS_DIR = OUT_DIR / "results"
FIGURES_DIR = ROOT / "docs" / "figures"

# Window functions (LAG, running SUM, named WINDOW clauses) need SQLite 3.25+.
MIN_SQLITE = (3, 25, 0)


def check_sqlite_version() -> None:
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        need = ".".join(map(str, MIN_SQLITE))
        raise RuntimeError(
            f"SQLite {sqlite3.sqlite_version} is too old; window functions need {need}+"
        )


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open a connection with foreign-key enforcement switched on.

    Pass ":memory:" for a throw-away database (used by the tests).
    """
    check_sqlite_version()
    target = str(DB_PATH if path is None else path)
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(target)
    con.execute("PRAGMA foreign_keys = ON")
    con.row_factory = sqlite3.Row
    return con


def read_sql(*parts: str) -> str:
    return SQL_DIR.joinpath(*parts).read_text(encoding="utf-8")


def run_script(con: sqlite3.Connection, *parts: str) -> None:
    con.executescript(read_sql(*parts))


def build_schema(con: sqlite3.Connection) -> None:
    """Create tables, indexes, parsing view, analysis views and reference data."""
    run_script(con, "01_schema.sql")
    run_script(con, "02_parse_view.sql")
    run_script(con, "03_views.sql")
    run_script(con, "seed", "reference_data.sql")
    con.commit()
