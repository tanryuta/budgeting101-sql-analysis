"""Loading a Budgeting 101 app export: the contract between the two projects (decision D27).

The fixture data/app_export/sample_budgeting101_sql.csv was saved by the app's Export to SQL
button from its six example months. The app's own tests (tests/sqlexport.test.js in
tanryuta/budgeting101) pin down the same format from the other side.
"""
import csv
import tempfile
import unittest
from pathlib import Path

from scripts import common, load_app_export, run_checks, run_queries
from tests.helpers import rows

FIXTURE = common.ROOT / "data" / "app_export" / "sample_budgeting101_sql.csv"
HDR = "Date,Description,Amount,Balance,Category"


class AppExportTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db = self.dir / "app.db"

    def tearDown(self):
        self.tmp.cleanup()

    def load_text(self, lines):
        path = self.dir / "export.csv"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return load_app_export.load(path, self.db)

    def con(self):
        return common.connect(self.db)


class SampleExport(AppExportTestCase):
    def setUp(self):
        super().setUp()
        self.summary = load_app_export.load(FIXTURE, self.db)
        with open(FIXTURE, newline="", encoding="utf-8") as fh:
            self.csv = list(csv.DictReader(fh))

    def test_every_row_is_loaded_and_none_rejected(self):
        self.assertEqual(self.summary["read"], len(self.csv))
        self.assertEqual(self.summary["loaded"], len(self.csv))
        self.assertEqual(self.summary["rejected"], 0)
        self.assertEqual(self.summary["duplicates_skipped"], 0)

    def test_the_apps_categories_are_kept_for_every_row(self):
        got = {(r["description_raw"], r["txn_date"]): r["category"]
               for r in rows(self.con(), "SELECT description_raw, txn_date, category FROM v_transactions")}
        want = {(r["Description"], r["Date"]): r["Category"] for r in self.csv}
        self.assertEqual(got, want)
        self.assertEqual(rows(self.con(), "SELECT COUNT(*) AS n FROM v_transactions WHERE merchant = 'Unmapped'")[0]["n"], 0)

    def test_monthly_totals_match_the_export_to_the_cent(self):
        want = {}
        for r in self.csv:
            cents = int(r["Amount"].replace(".", ""))
            inc, spend = want.setdefault(r["Date"][:7], [0, 0])
            want[r["Date"][:7]] = [inc + max(cents, 0), spend + max(-cents, 0)]
        got = {r["month"]: [r["income_cents"], r["spend_cents"]]
               for r in rows(self.con(), "SELECT * FROM v_monthly_totals")}
        self.assertEqual(got, want)

    def test_only_the_apps_account_and_categories_are_left(self):
        con = self.con()
        self.assertEqual([r["name"] for r in rows(con, "SELECT name FROM accounts")], ["budgeting101_app"])
        cats = {r["name"]: r["kind"] for r in rows(con, "SELECT name, kind FROM categories")}
        self.assertEqual(cats.pop("Uncategorized"), "expense")
        self.assertEqual(cats, {c: ("income" if c == "Income" else "expense") for c in {r["Category"] for r in self.csv}})

    def test_no_error_level_check_fails_and_the_running_balance_reconciles(self):
        results = {r["check"]: r for r in run_checks.run_all(self.con())}
        self.assertFalse([k for k, r in results.items() if r["status"] == "FAIL"])
        self.assertEqual(results["c04_balance_reconciliation"]["rows"], 0)
        self.assertEqual(results["c03_calendar_gaps"]["rows"], 0)

    def test_every_analysis_query_runs(self):
        con = self.con()
        for path in sorted((common.SQL_DIR / "queries").glob("*.sql")):
            with self.subTest(query=path.stem):
                con.execute(path.read_text(encoding="utf-8")).fetchall()
        recurring = {r["merchant"] for r in rows(con, (common.SQL_DIR / "queries" / "q05_recurring_charges.sql").read_text())}
        self.assertEqual(recurring, {"Rent", "Subscriptions"})   # the fixed items in the example budget

    def test_loading_again_gives_the_same_database(self):
        again = load_app_export.load(FIXTURE, self.db)
        self.assertEqual(again["loaded"], self.summary["loaded"])
        self.assertEqual(rows(self.con(), "SELECT COUNT(*) AS n FROM transactions")[0]["n"], len(self.csv))


class Validation(AppExportTestCase):
    def test_a_file_that_is_not_an_export_is_refused(self):
        with self.assertRaises(SystemExit) as e:
            self.load_text(["Date,Description,Amount,Balance", "2026-01-01,Pay,1.00,1.00"])
        self.assertIn("not a Budgeting 101 export", str(e.exception))

    def test_a_row_with_the_wrong_number_of_columns_is_refused(self):
        with self.assertRaises(SystemExit) as e:
            self.load_text([HDR, "2026-01-01,Pay,1.00,1.00"])
        self.assertIn("Line 2", str(e.exception))

    def test_a_category_with_money_in_and_out_is_refused(self):
        with self.assertRaises(SystemExit) as e:
            self.load_text([HDR, "2026-01-01,Pay,100.00,100.00,Misc", "2026-01-01,Shop,-5.00,95.00,Misc"])
        self.assertIn("both money in and money out", str(e.exception))

    def test_a_description_in_two_categories_is_refused(self):
        with self.assertRaises(SystemExit) as e:
            self.load_text([HDR, "2026-01-01,Amazon,-5.00,-5.00,Shopping", "2026-02-01,amazon,-5.00,-10.00,Food"])
        self.assertIn("two categories", str(e.exception))

    def test_like_wildcards_in_a_description_are_refused(self):
        with self.assertRaises(SystemExit):
            self.load_text([HDR, "2026-01-01,50% off,-5.00,-5.00,Shopping"])

    def test_the_synthetic_database_is_never_overwritten(self):
        with self.assertRaises(SystemExit):
            load_app_export.load(FIXTURE, common.DB_PATH)


class Matching(AppExportTestCase):
    def test_rules_match_the_whole_description_only(self):
        # 'Rent' must not swallow 'Rental car', and case or accents must not break a match.
        self.load_text([HDR,
                        "2026-01-01,Pay,3000.00,3000.00,Income",
                        "2026-01-01,Rent,-1000.00,2000.00,Housing",
                        "2026-01-01,Rental car,-200.00,1800.00,Travel",
                        "2026-01-01,Café Olé,-10.00,1790.00,Food"])
        got = {r["description_raw"]: r["category"] for r in rows(self.con(), "SELECT * FROM v_transactions")}
        self.assertEqual(got, {"Pay": "Income", "Rent": "Housing", "Rental car": "Travel", "Café Olé": "Food"})

    def test_bad_rows_are_quarantined_like_any_other_file(self):
        s = self.load_text([HDR, "2026-01-01,Pay,3000.00,3000.00,Income", "2026-01-xx,Shop,-5.00,2995.00,Food",
                            "2026-01-01,Shop,-5,2995.00,Food"])
        self.assertEqual((s["loaded"], s["rejected"]), (1, 2))
        reasons = sorted(r["reason"] for r in rows(self.con(), "SELECT reason FROM rejected_rows"))
        self.assertEqual(reasons, ["bad_amount", "bad_date"])


class SeparateResults(unittest.TestCase):
    def test_query_results_for_an_app_database_never_overwrite_the_main_results(self):
        self.assertEqual(run_queries.results_dir_for(common.DB_PATH), common.RESULTS_DIR)
        self.assertEqual(run_queries.results_dir_for(common.OUT_DIR / "app.db"), common.OUT_DIR / "results_app")


if __name__ == "__main__":
    unittest.main()
