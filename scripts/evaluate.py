"""Score every cleaning / analysis step against the generator's ground truth.

Because the data is synthetic, the correct answer for every row is known
(data/ground_truth.csv), so each step can be measured like a classifier:
precision, recall, accuracy; with a baseline to compare against (decision D15).

Run:  python -m scripts.evaluate        (writes docs/EVALUATION.md and outputs/evaluation.json)
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3

from scripts import common


def load_ground_truth(con: sqlite3.Connection, path=None) -> None:
    con.execute("DROP TABLE IF EXISTS temp.gt")
    con.execute("""CREATE TEMP TABLE gt (
        file TEXT, source_row INTEGER, true_merchant TEXT, true_category TEXT,
        true_amount_cents INTEGER, is_reexport_duplicate INTEGER, is_legit_repeat INTEGER,
        corruption TEXT, event TEXT)""")
    with open(path or common.GROUND_TRUTH, newline="", encoding="utf-8") as fh:
        rows = [(r["file"], int(r["source_row"]), r["true_merchant"], r["true_category"],
                 int(r["true_amount_cents"]), int(r["is_reexport_duplicate"]),
                 int(r["is_legit_repeat"]), r["corruption"], r["event"]) for r in csv.DictReader(fh)]
    con.executemany("INSERT INTO gt VALUES (?,?,?,?,?,?,?,?,?)", rows)


def prf(tp: int, fp: int, fn: int) -> dict:
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return {"tp": tp, "fp": fp, "fn": fn,
            "precision": None if precision is None else round(precision, 4),
            "recall": None if recall is None else round(recall, 4)}


def eval_quarantine(con) -> dict:
    q = lambda sql: con.execute(sql).fetchone()[0]
    tp = q("SELECT COUNT(*) FROM rejected_rows r JOIN gt ON gt.file = r.file_name AND gt.source_row = r.source_row WHERE gt.corruption <> ''")
    fp = q("SELECT COUNT(*) FROM rejected_rows r JOIN gt ON gt.file = r.file_name AND gt.source_row = r.source_row WHERE gt.corruption = ''")
    fn = q("SELECT COUNT(*) FROM gt WHERE corruption <> '' AND NOT EXISTS (SELECT 1 FROM rejected_rows r WHERE r.file_name = gt.file AND r.source_row = gt.source_row)")
    same = q("SELECT COUNT(*) FROM rejected_rows r JOIN gt ON gt.file = r.file_name AND gt.source_row = r.source_row WHERE gt.corruption = r.reason")
    out = prf(tp, fp, fn)
    out["reason_code_correct"] = same
    return out


def eval_dedupe(con) -> dict:
    sql = """
    WITH f AS (
        SELECT p.file_name, p.source_row, g.is_reexport_duplicate AS truth, g.is_legit_repeat AS legit,
               ROW_NUMBER() OVER (PARTITION BY p.naive_key ORDER BY p.file_name, p.source_row) AS rn_naive,
               ROW_NUMBER() OVER (PARTITION BY p.dedupe_key ORDER BY p.file_name, p.source_row) AS rn_bal
        FROM v_stg_parsed p JOIN gt g ON g.file = p.file_name AND g.source_row = p.source_row
        WHERE p.reject_reason IS NULL)
    SELECT 'no_dedupe'     AS strategy, 0, 0, SUM(truth = 1) FROM f
    UNION ALL
    SELECT 'naive_key (date+description+amount)',
           SUM(rn_naive > 1 AND truth = 1), SUM(rn_naive > 1 AND truth = 0), SUM(rn_naive = 1 AND truth = 1) FROM f
    UNION ALL
    SELECT 'balance_aware_key (production)',
           SUM(rn_bal > 1 AND truth = 1), SUM(rn_bal > 1 AND truth = 0), SUM(rn_bal = 1 AND truth = 1) FROM f"""
    out = {}
    for strategy, tp, fp, fn in con.execute(sql).fetchall():
        out[strategy] = prf(tp or 0, fp or 0, fn or 0)
    out["legit_repeats_in_data"] = con.execute("SELECT SUM(is_legit_repeat) FROM gt").fetchone()[0]
    return out


def eval_categorization(con) -> dict:
    base = """FROM transactions t
              JOIN gt ON gt.file = t.source_file AND gt.source_row = t.source_row
              JOIN merchants m ON m.merchant_id = t.merchant_id
              JOIN categories c ON c.category_id = m.category_id
              WHERE gt.true_category NOT IN ('Income', 'Transfer')"""
    q = lambda sql: con.execute(sql).fetchone()[0]
    n = q(f"SELECT COUNT(*) {base}")
    mapped = q(f"SELECT COUNT(*) {base} AND m.name <> 'Unmapped'")
    correct = q(f"SELECT COUNT(*) {base} AND m.name <> 'Unmapped' AND c.name = gt.true_category")
    spend_all = q(f"SELECT SUM(ABS(t.amount_cents)) {base}")
    spend_mapped = q(f"SELECT SUM(ABS(t.amount_cents)) {base} AND m.name <> 'Unmapped'")
    spend_correct = q(f"SELECT SUM(ABS(t.amount_cents)) {base} AND m.name <> 'Unmapped' AND c.name = gt.true_category")
    wrong = [dict(pipeline=r[0], truth=r[1], rows=r[2]) for r in con.execute(
        f"SELECT c.name, gt.true_category, COUNT(*) {base} AND m.name <> 'Unmapped' AND c.name <> gt.true_category "
        "GROUP BY 1, 2 ORDER BY 3 DESC")]
    return {"transactions": n,
            "coverage_by_count": round(mapped / n, 4), "coverage_by_spend": round(spend_mapped / spend_all, 4),
            "accuracy_when_mapped_by_count": round(correct / mapped, 4),
            "accuracy_when_mapped_by_spend": round(spend_correct / spend_mapped, 4),
            "misclassifications": wrong}


def run_query(con, name: str):
    cur = con.execute((common.SQL_DIR / "queries" / f"{name}.sql").read_text(encoding="utf-8"))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def anomaly_cells(con, z=None) -> set:
    """Months/categories flagged by q03, optionally overriding the z threshold (used by tuning)."""
    sql = (common.SQL_DIR / "queries" / "q03_anomalies.sql").read_text(encoding="utf-8")
    if z is not None:
        sql = re.sub(r"[\d.]+ AS z\b", f"{z} AS z", sql)
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return {(r[0], r[1]) for r in (tuple(x) for x in cur.fetchall()) if dict(zip(cols, r))["is_anomaly"]}


def planted_cells(con) -> set:
    return {(r[0], r[1]) for r in con.execute(
        """SELECT SUBSTR(t.txn_date, 1, 7), c.name FROM transactions t
           JOIN gt ON gt.file = t.source_file AND gt.source_row = t.source_row
           JOIN merchants m ON m.merchant_id = t.merchant_id JOIN categories c ON c.category_id = m.category_id
           WHERE gt.event = 'anomaly'""")}


def eval_anomalies(con) -> dict:
    flagged = anomaly_cells(con)
    planted = planted_cells(con)
    out = prf(len(flagged & planted), len(flagged - planted), len(planted - flagged))
    out.update(planted=sorted(planted), false_positives=sorted(flagged - planted),
               missed=sorted(planted - flagged))
    return out


def eval_recurring(con) -> dict:
    meta = json.loads(common.META_PATH.read_text(encoding="utf-8"))
    fixed, variable = set(meta["fixed_recurring_merchants"]), set(meta["variable_recurring_merchants"])
    found = {r["merchant"] for r in run_query(con, "q05_recurring_charges")}
    out = prf(len(found & (fixed | variable)), len(found - fixed - variable), len(fixed - found))
    out.update(fixed_found=len(found & fixed), fixed_total=len(fixed),
               false_positives=sorted(found - fixed - variable), variable_found=sorted(found & variable))
    steps = run_query(con, "q06_price_changes")
    out["price_changes_found"] = [dict(merchant=r["merchant"], month=r["change_month"], pct=r["pct_change"]) for r in steps]
    return out


def eval_reconciliation(con) -> dict:
    breaks = con.execute((common.SQL_DIR / "checks" / "c04_balance_reconciliation.sql").read_text(encoding="utf-8")).fetchall()
    explained = sum(r["delta_cents"] for r in breaks)
    lost = con.execute("SELECT SUM(true_amount_cents) FROM gt WHERE corruption <> ''").fetchone()[0]
    return {"balance_breaks_found": len(breaks), "net_missing_cents_per_reconciliation": explained,
            "net_amount_of_quarantined_rows_cents": lost, "exact_match": explained == lost}


def eval_forecast(con) -> list:
    return run_query(con, "q09_forecast_backtest")


def evaluate(con) -> dict:
    load_ground_truth(con)
    return {"quarantine": eval_quarantine(con), "dedupe": eval_dedupe(con),
            "categorization": eval_categorization(con), "anomalies": eval_anomalies(con),
            "recurring": eval_recurring(con), "reconciliation": eval_reconciliation(con),
            "forecast_backtest": eval_forecast(con)}


def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def to_markdown(r: dict) -> str:
    d, c, a, rec = r["dedupe"], r["categorization"], r["anomalies"], r["recurring"]
    price_changes = ", ".join("%s %s (%+.1f%%)" % (p["merchant"], p["month"], p["pct"]) for p in rec["price_changes_found"])
    L = ["# Evaluation on the synthetic dataset", "",
         "> Generated by `python -m scripts.evaluate`. The dataset is **synthetic and seeded**, so these numbers are",
         "> exactly reproducible, but they describe this generator, not real bank data. See decision D15 in",
         "> [DECISIONS.md](DECISIONS.md) for why synthetic data was chosen and how to repeat this on real data.", ""]
    q = r["quarantine"]
    L += ["## 1. Validation and quarantine", "",
          "| Metric | Value |", "| --- | --- |",
          f"| Corrupt rows injected | {q['tp'] + q['fn']} |",
          f"| Caught and quarantined (recall) | {q['tp']} ({pct(q['recall'])}) |",
          f"| Valid rows wrongly rejected | {q['fp']} |",
          f"| Quarantined with the correct reason code | {q['reason_code_correct']} of {q['tp']} |", "",
          "## 2. Duplicate detection: why the running balance is in the key", "",
          f"The data contains injected re-export duplicates **and** {d['legit_repeats_in_data']} genuine repeat purchases "
          "(two identical coffees the same day).", "",
          "| Strategy | Duplicates removed correctly | Genuine rows wrongly removed | Duplicates missed | Precision | Recall |",
          "| --- | --- | --- | --- | --- | --- |"]
    for k in ("no_dedupe", "naive_key (date+description+amount)", "balance_aware_key (production)"):
        v = d[k]
        L.append(f"| {k} | {v['tp']} | {v['fp']} | {v['fn']} | {pct(v['precision'])} | {pct(v['recall'])} |")
    L += ["", "## 3. Merchant mapping and categorization", "",
          "| Metric | By transaction count | By dollar value |", "| --- | --- | --- |",
          f"| Coverage (matched a rule) | {pct(c['coverage_by_count'])} | {pct(c['coverage_by_spend'])} |",
          f"| Accuracy when matched | {pct(c['accuracy_when_mapped_by_count'])} | {pct(c['accuracy_when_mapped_by_spend'])} |", ""]
    if c["misclassifications"]:
        L += ["Misclassifications (rule category vs. true category):", ""]
        L += [f"- {m['rows']} row(s): rule says **{m['pipeline']}**, truth is **{m['truth']}**" for m in c["misclassifications"]]
        L += [""]
    L += ["## 4. Anomaly detection (q03)", "",
          f"Planted spikes: {', '.join(f'{m} {k}' for m, k in a['planted'])}.", "",
          "| Metric | Value |", "| --- | --- |",
          f"| Planted spikes found | {a['tp']} of {a['tp'] + a['fn']} |",
          f"| False alarms | {a['fp']}{' (' + ', '.join(f'{m} {k}' for m, k in a['false_positives']) + ')' if a['false_positives'] else ''} |", "",
          "## 5. Recurring charges and price changes (q05, q06)", "",
          "| Metric | Value |", "| --- | --- |",
          f"| Fixed recurring charges found | {rec['fixed_found']} of {rec['fixed_total']} |",
          f"| Variable bill also found | {', '.join(rec['variable_found']) or 'none'} |",
          f"| Precision (merchants flagged that are real bills) | {pct(rec['precision'])} |",
          f"| False positives | {', '.join(rec['false_positives']) or 'none'} |",
          f"| Price changes found | {price_changes} |", "",
          "## 6. Balance reconciliation (check c04)", "",
          "| Metric | Value |", "| --- | --- |",
          f"| Gaps in the running balance found | {r['reconciliation']['balance_breaks_found']} |",
          f"| Net amount missing according to reconciliation | {r['reconciliation']['net_missing_cents_per_reconciliation'] / 100:,.2f} |",
          f"| Net amount of the quarantined rows (truth) | {r['reconciliation']['net_amount_of_quarantined_rows_cents'] / 100:,.2f} |",
          f"| Exact match | {'yes' if r['reconciliation']['exact_match'] else 'no'} |", "",
          "## 7. Forecast backtest (q09)", "",
          "Forecasting next month's total spend using only earlier months (no look-ahead):", "",
          "| Method | Months scored | MAE ($) | MAPE |", "| --- | --- | --- | --- |"]
    for f in r["forecast_backtest"]:
        L.append(f"| {f['method']} | {f['months_scored']} | {f['mae_dollars']:,.2f} | {f['mape_pct']}% |")
    return "\n".join(L) + "\n"


def main():
    con = common.connect()
    results = evaluate(con)
    common.OUT_DIR.mkdir(exist_ok=True)
    (common.OUT_DIR / "evaluation.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    md = to_markdown(results)
    (common.ROOT / "docs" / "EVALUATION.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
