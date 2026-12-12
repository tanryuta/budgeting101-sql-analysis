"""Run every analysis query in sql/queries, save the full result as CSV and print a preview.

Run:  python -m scripts.run_queries [--rows 8] [q03 q09 ...]   (names are optional filters)
"""
from __future__ import annotations

import argparse
import csv

from scripts import common


def fmt(v) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:,.2f}"
    return str(v)


def print_table(cols, rows, limit):
    shown = rows[:limit]
    widths = [max(len(c), *(len(fmt(r[i])) for r in shown)) if shown else len(c) for i, c in enumerate(cols)]
    print("  " + "  ".join(c.ljust(w) for c, w in zip(cols, widths)))
    for r in shown:
        print("  " + "  ".join(fmt(v).ljust(w) for v, w in zip(r, widths)))
    if len(rows) > limit:
        print(f"  ... {len(rows) - limit} more rows (full result in outputs/results/)")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("names", nargs="*", help="only run queries whose file name starts with one of these")
    ap.add_argument("--rows", type=int, default=8)
    args = ap.parse_args(argv)

    common.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    con = common.connect()
    for path in sorted((common.SQL_DIR / "queries").glob("*.sql")):
        if args.names and not any(path.stem.startswith(n) for n in args.names):
            continue
        cur = con.execute(path.read_text(encoding="utf-8"))
        cols = [d[0] for d in cur.description]
        rows = [tuple(r) for r in cur.fetchall()]
        with open(common.RESULTS_DIR / f"{path.stem}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(cols)
            w.writerows(rows)
        first_line = path.read_text(encoding="utf-8").splitlines()[0].lstrip("- ").strip()
        print(f"\n{path.stem}: {first_line}  [{len(rows)} rows]")
        print_table(cols, rows, args.rows)


if __name__ == "__main__":
    main()
