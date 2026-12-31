"""Run every data-quality check in sql/checks and report pass/fail.

Each check is a SELECT that returns the rows that VIOLATE an expectation, so "zero
rows" means "pass". The first comment line declares the severity:
    -- severity: error     -> a failure makes this script exit with status 1
    -- severity: warning   -> reported, does not fail the run
    -- severity: info      -> informational listing (never "fails")

Run:  python -m scripts.run_checks [--db outputs/app.db]
"""
from __future__ import annotations

import argparse
import re
import sys

from scripts import common


def severity_of(sql: str) -> str:
    m = re.search(r"--\s*severity:\s*(\w+)", sql)
    return m.group(1).lower() if m else "error"


def run_all(con) -> list[dict]:
    results = []
    for path in sorted((common.SQL_DIR / "checks").glob("*.sql")):
        sql = path.read_text(encoding="utf-8")
        rows = con.execute(sql).fetchall()
        sev = severity_of(sql)
        status = "INFO" if sev == "info" else ("PASS" if not rows else ("FAIL" if sev == "error" else "WARN"))
        results.append({"check": path.stem, "severity": sev, "rows": len(rows), "status": status, "sample": rows[:3]})
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=str(common.DB_PATH), help="database to check")
    args = ap.parse_args(argv)
    con = common.connect(args.db)
    results = run_all(con)
    print(f"{'check':<32}{'severity':<10}{'rows':>6}  status")
    for r in results:
        print(f"{r['check']:<32}{r['severity']:<10}{r['rows']:>6}  {r['status']}")
    failed = [r for r in results if r["status"] == "FAIL"]
    print(f"\n{len(failed)} failing error-level check(s).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
