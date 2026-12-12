"""Measure the performance and correctness claims behind the design decisions.

Nothing here is asserted from memory: each experiment prints what it measured.
Timings depend on the machine, so docs/BENCHMARKS.md reports RATIOS and shapes (how
much faster, how does cost grow) rather than absolute seconds. Re-run to reproduce:

    python -m scripts.benchmarks            # all experiments, ~1-2 minutes
    python -m scripts.benchmarks money      # just one of: money, index, scaling, batching

Experiments
  money     D03  floating-point vs integer cents (round-off error accumulation)
  index     D11  EXPLAIN QUERY PLAN and timings with / without indexes, incl. a covering index
  scaling   D18  window function vs correlated subquery: how does run time grow with n?
  batching  D16  cost of committing every row vs one transaction (write I/O)
"""
from __future__ import annotations

import json
import os
import random
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

from scripts import common


def timed(fn, repeats: int = 5) -> float:
    """Best-of-N wall time in seconds (best-of reduces noise from other processes)."""
    best = float("inf")
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best


# --------------------------------------------------------------------------- money
def bench_money(n: int = 200_000) -> dict:
    rng = random.Random(7)
    amounts = [rng.randint(-50_000, 50_000) or 1 for _ in range(n)]          # cents
    exact_cents = sum(amounts)
    float_total = 0.0
    for c in amounts:
        float_total += c / 100.0
    drift = abs(float_total - exact_cents / 100.0)

    # Balance reconciliation the way a bank export gives it: decimal STRINGS that are
    # parsed into numbers, then checked with  previous balance + amount = balance.
    def money_str(c):
        s = "-" if c < 0 else ""
        return f"{s}{abs(c) // 100}.{abs(c) % 100:02d}"
    bal, rows = 100_000_00, []
    for c in amounts:
        bal += c
        rows.append((money_str(c), money_str(bal), c, bal))
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE r (i INTEGER PRIMARY KEY, amt REAL, bal REAL, amt_c INTEGER, bal_c INTEGER)")
    con.executemany("INSERT INTO r (amt, bal, amt_c, bal_c) VALUES (CAST(? AS REAL), CAST(? AS REAL), ?, ?)", rows)
    q = """WITH x AS (SELECT {a} AS amt, {b} AS bal, LAG({b}) OVER (ORDER BY i) AS prev FROM r)
           SELECT SUM(prev + amt <> bal), COUNT(prev) FROM x WHERE prev IS NOT NULL"""
    bad_real, total = con.execute(q.format(a="amt", b="bal")).fetchone()
    bad_int, _ = con.execute(q.format(a="amt_c", b="bal_c")).fetchone()
    return {"rows": n, "float_sum_error_dollars": drift,
            "real_equality_failures": bad_real, "real_equality_checked": total,
            "real_failure_pct": round(100 * bad_real / total, 2),
            "integer_equality_failures": bad_int}


# --------------------------------------------------------------------------- index
def make_db(path: Path, n: int, indexes: bool) -> sqlite3.Connection:
    con = sqlite3.connect(str(path))
    con.execute("""CREATE TABLE transactions (txn_id INTEGER PRIMARY KEY, account_id INTEGER, txn_date TEXT,
                   merchant_id INTEGER, amount_cents INTEGER)""")
    rng = random.Random(11)
    rows = []
    for i in range(n):
        d = f"20{22 + rng.randint(0, 4)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
        rows.append((rng.randint(1, 2), d, rng.randint(1, 40), -rng.randint(100, 20_000)))
    with con:
        con.executemany("INSERT INTO transactions (account_id, txn_date, merchant_id, amount_cents) VALUES (?,?,?,?)", rows)
    if indexes:
        with con:
            con.execute("CREATE INDEX idx_txn_date ON transactions (txn_date)")
            con.execute("CREATE INDEX idx_txn_merchant_date ON transactions (merchant_id, txn_date)")
    return con


def plan(con, sql) -> str:
    return " | ".join(r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql))


def bench_index(n: int = 200_000) -> dict:
    queries = {
        "one month of transactions (date range)":
            "SELECT COUNT(*), SUM(amount_cents) FROM transactions WHERE txn_date >= '2024-03-01' AND txn_date < '2024-04-01'",
        "one merchant, one year (merchant + date)":
            "SELECT SUM(amount_cents) FROM transactions WHERE merchant_id = 7 AND txn_date >= '2024-01-01' AND txn_date < '2025-01-01'",
    }
    out = {"rows": n, "queries": {}}
    with tempfile.TemporaryDirectory() as tmp:
        plain = make_db(Path(tmp) / "plain.db", n, indexes=False)
        indexed = make_db(Path(tmp) / "indexed.db", n, indexes=True)
        for name, sql in queries.items():
            t_plain = timed(lambda: plain.execute(sql).fetchall())
            t_idx = timed(lambda: indexed.execute(sql).fetchall())
            out["queries"][name] = {"plan_without_index": plan(plain, sql), "plan_with_index": plan(indexed, sql),
                                    "ms_without": round(t_plain * 1000, 2), "ms_with": round(t_idx * 1000, 2),
                                    "speedup_x": round(t_plain / t_idx, 1)}
        # covering index: the index itself contains every column the query needs, so the
        # table is never touched (fewer pages read, better locality)
        rollup = "SELECT SUBSTR(txn_date, 1, 7), SUM(amount_cents) FROM transactions GROUP BY 1"
        t_before = timed(lambda: indexed.execute(rollup).fetchall())
        plan_before = plan(indexed, rollup)
        with indexed:
            indexed.execute("CREATE INDEX idx_cover ON transactions (txn_date, amount_cents)")
        t_after = timed(lambda: indexed.execute(rollup).fetchall())
        out["covering_index"] = {"query": rollup, "plan_before": plan_before, "plan_after": plan(indexed, rollup),
                                 "ms_before": round(t_before * 1000, 2), "ms_after": round(t_after * 1000, 2),
                                 "speedup_x": round(t_before / t_after, 1)}
        # the price of an index: every INSERT must also update it
        def insert_cost(indexes):
            c = sqlite3.connect(":memory:")
            c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, d TEXT, m INTEGER, a INTEGER)")
            if indexes:
                c.execute("CREATE INDEX i1 ON t (d)")
                c.execute("CREATE INDEX i2 ON t (m, d)")
                c.execute("CREATE INDEX i3 ON t (d, a)")
            rng = random.Random(3)
            rows = [(f"2024-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}", rng.randint(1, 40), rng.randint(1, 9999)) for _ in range(n)]
            t0 = time.perf_counter()
            with c:
                c.executemany("INSERT INTO t (d, m, a) VALUES (?,?,?)", rows)
            return time.perf_counter() - t0
        t0, t3 = insert_cost(False), insert_cost(True)
        out["insert_cost"] = {"seconds_no_index": round(t0, 3), "seconds_3_indexes": round(t3, 3), "slowdown_x": round(t3 / t0, 2)}
        plain.close(); indexed.close()
    return out


# --------------------------------------------------------------------------- scaling
def bench_scaling(sizes=(4_000, 8_000, 16_000, 32_000)) -> dict:
    window = """SELECT txn_id, SUM(amount_cents) OVER (PARTITION BY merchant_id ORDER BY txn_date, txn_id) FROM transactions"""
    correlated = """SELECT t.txn_id, (SELECT SUM(t2.amount_cents) FROM transactions t2
                    WHERE t2.merchant_id = t.merchant_id AND (t2.txn_date, t2.txn_id) <= (t.txn_date, t.txn_id))
                    FROM transactions t"""
    res = {"sizes": list(sizes), "window_s": [], "correlated_s": []}
    with tempfile.TemporaryDirectory() as tmp:
        for n in sizes:
            con = make_db(Path(tmp) / f"s{n}.db", n, indexes=True)     # indexes help the correlated version too
            res["window_s"].append(round(timed(lambda: con.execute(window).fetchall(), 3), 4))
            res["correlated_s"].append(round(timed(lambda: con.execute(correlated).fetchall(), 2), 4))
            con.close()
    ratio = lambda xs: [round(b / a, 2) for a, b in zip(xs, xs[1:])]
    res["window_growth_per_doubling"] = ratio(res["window_s"])
    res["correlated_growth_per_doubling"] = ratio(res["correlated_s"])
    return res


# --------------------------------------------------------------------------- batching
def bench_batching(n_slow: int = 2_000, n_fast: int = 100_000) -> dict:
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        def fresh(name, wal=False):
            p = Path(tmp) / name
            c = sqlite3.connect(str(p), isolation_level=None)       # autocommit: we control transactions
            if wal:
                c.execute("PRAGMA journal_mode = WAL")
            c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, d TEXT, a INTEGER)")
            return c
        row = lambda i: (f"2024-01-{i % 28 + 1:02d}", i)
        c = fresh("a.db")
        t0 = time.perf_counter()
        for i in range(n_slow):
            c.execute("INSERT INTO t (d, a) VALUES (?, ?)", row(i))              # each row = its own transaction
        out["commit_every_row_rows_per_s"] = round(n_slow / (time.perf_counter() - t0))
        c = fresh("b.db", wal=True)
        t0 = time.perf_counter()
        for i in range(n_slow):
            c.execute("INSERT INTO t (d, a) VALUES (?, ?)", row(i))
        out["commit_every_row_wal_rows_per_s"] = round(n_slow / (time.perf_counter() - t0))
        c = fresh("c.db")
        data = [row(i) for i in range(n_fast)]
        t0 = time.perf_counter()
        c.execute("BEGIN")
        c.executemany("INSERT INTO t (d, a) VALUES (?, ?)", data)
        c.execute("COMMIT")
        out["single_transaction_rows_per_s"] = round(n_fast / (time.perf_counter() - t0))
    out["batch_vs_per_row_speedup_x"] = round(out["single_transaction_rows_per_s"] / out["commit_every_row_rows_per_s"], 1)
    out["rows_timed_per_row_mode"] = n_slow
    out["rows_timed_batch_mode"] = n_fast
    return out


EXPERIMENTS = {"money": bench_money, "index": bench_index, "scaling": bench_scaling, "batching": bench_batching}


def main(argv=None) -> dict:
    names = (argv if argv is not None else sys.argv[1:]) or list(EXPERIMENTS)
    results = {}
    for name in names:
        print(f"\n=== {name} ===")
        results[name] = EXPERIMENTS[name]()
        print(json.dumps(results[name], indent=2))
    results["environment"] = {"sqlite": sqlite3.sqlite_version, "python": sys.version.split()[0],
                              "cpu_count": os.cpu_count()}
    common.OUT_DIR.mkdir(exist_ok=True)
    path = common.OUT_DIR / "benchmarks.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    old.update(results)
    path.write_text(json.dumps(old, indent=2), encoding="utf-8")
    return results


if __name__ == "__main__":
    main()
