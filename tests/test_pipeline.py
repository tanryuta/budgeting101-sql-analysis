"""End-to-end: regenerate the seeded dataset, load it, and score every step against ground truth.

These assertions are the numbers quoted in README.md and docs/EVALUATION.md, so if a change
to the SQL or the generator moves them, this file fails and the documentation must be updated.
"""
import filecmp
import json
import tempfile
import unittest
from pathlib import Path

from scripts import common, evaluate, generate_data, load_db, run_checks


class SeededPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        generate_data.generate(42, 24, t / "raw", t / "gt.csv", t / "meta.json")
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            cls.summary = load_db.main(["--db", str(t / "p.db"), "--raw", str(t / "raw"), "--reset"])
        cls.con = common.connect(t / "p.db")
        evaluate.load_ground_truth(cls.con, t / "gt.csv")
        cls.dir = t

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()

    # ---- generator
    def test_generator_is_deterministic_and_matches_committed_data(self):
        for name in ("chequing.csv", "credit_card.csv"):
            self.assertTrue(filecmp.cmp(self.dir / "raw" / name, common.RAW_DIR / name, shallow=False),
                            f"{name} differs from data/raw; regenerate with python -m scripts.generate_data")

    def test_different_seed_gives_different_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            generate_data.generate(7, 24, Path(tmp) / "raw", Path(tmp) / "g.csv", Path(tmp) / "m.json")
            self.assertFalse(filecmp.cmp(self.dir / "raw" / "credit_card.csv", Path(tmp) / "raw" / "credit_card.csv", shallow=False))

    def test_every_mapped_merchant_the_generator_uses_exists_in_the_reference_data(self):
        known = {r[0] for r in self.con.execute("SELECT name FROM merchants")}
        unmapped = {n for n, _ in generate_data.UNMAPPED_SHOPS}
        used = {r[0] for r in self.con.execute("SELECT DISTINCT true_merchant FROM gt")}
        self.assertEqual(used - known - unmapped, set())

    # ---- load accounting
    def test_row_counts_match_the_injected_problems(self):
        gt = lambda sql: self.con.execute(sql).fetchone()[0]
        injected_dups = gt("SELECT SUM(is_reexport_duplicate) FROM gt")
        injected_corrupt = gt("SELECT COUNT(*) FROM gt WHERE corruption <> ''")
        self.assertEqual(sum(s["duplicates_skipped"] for s in self.summary), injected_dups)
        self.assertEqual(sum(s["rejected"] for s in self.summary), injected_corrupt)

    def test_error_level_checks_all_pass(self):
        failed = [r for r in run_checks.run_all(self.con) if r["status"] == "FAIL"]
        self.assertEqual(failed, [])

    # ---- the scores reported in the docs
    def test_quarantine_catches_every_corrupt_row_with_the_right_reason_and_no_false_rejections(self):
        q = evaluate.eval_quarantine(self.con)
        self.assertEqual((q["recall"], q["fp"]), (1.0, 0))
        self.assertEqual(q["reason_code_correct"], q["tp"])

    def test_balance_aware_dedupe_is_perfect_and_the_naive_key_is_not(self):
        d = evaluate.eval_dedupe(self.con)
        prod, naive = d["balance_aware_key (production)"], d["naive_key (date+description+amount)"]
        self.assertEqual((prod["precision"], prod["recall"]), (1.0, 1.0))
        self.assertEqual(naive["recall"], 1.0)
        self.assertLess(naive["precision"], 0.7)               # it deletes genuine repeat purchases
        self.assertEqual(naive["fp"], 13)

    def test_categorization_scores(self):
        c = evaluate.eval_categorization(self.con)
        self.assertGreaterEqual(c["coverage_by_spend"], 0.94)
        self.assertGreaterEqual(c["accuracy_when_mapped_by_count"], 0.98)
        self.assertEqual(c["misclassifications"][0], {"pipeline": "Health", "truth": "Shopping", "rows": 11})

    def test_anomaly_detector_finds_all_planted_spikes_without_false_alarms(self):
        a = evaluate.eval_anomalies(self.con)
        self.assertEqual((a["tp"], a["fp"], a["fn"]), (3, 0, 0))

    def test_recurring_detection_finds_every_fixed_charge(self):
        r = evaluate.eval_recurring(self.con)
        self.assertEqual((r["fixed_found"], r["fixed_total"]), (10, 10))
        self.assertEqual(r["false_positives"], ["Costco"])
        self.assertEqual({(p["merchant"], p["month"]) for p in r["price_changes_found"]},
                         {("Landlord Rent", "2026-01"), ("Rogers", "2026-03"), ("Netflix", "2026-04")})

    def test_reconciliation_recovers_the_exact_amount_lost_to_quarantine(self):
        r = evaluate.eval_reconciliation(self.con)
        self.assertTrue(r["exact_match"])
        self.assertEqual(r["balance_breaks_found"], 14)

    def test_seasonal_naive_is_the_best_forecast_baseline(self):
        f = evaluate.eval_forecast(self.con)
        self.assertEqual(f[0]["method"], "seasonal_naive")
        self.assertEqual({x["months_scored"] for x in f}, {12})

    def test_docs_evaluation_file_is_up_to_date(self):
        text = evaluate.to_markdown(evaluate.evaluate(self.con))
        committed = (common.ROOT / "docs" / "EVALUATION.md").read_text(encoding="utf-8")
        self.assertEqual(text, committed, "docs/EVALUATION.md is stale; run python -m scripts.evaluate")


if __name__ == "__main__":
    unittest.main()
