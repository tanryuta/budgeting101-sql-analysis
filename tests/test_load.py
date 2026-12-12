"""Parsing money without floats, quarantine reasons, merchant rules, dedupe and idempotency."""
import unittest

from tests.helpers import new_db, rows, stage_csv_text

HDR = "Date,Description,Amount,Balance"


class MoneyParsing(unittest.TestCase):
    def parse(self, amounts):
        con = new_db()
        lines = [HDR] + [f"2025-01-0{i + 1},SHOP {i},{a},100.00" for i, a in enumerate(amounts)]
        stage_csv_text(con, lines)
        return con

    def test_decimal_strings_become_exact_integer_cents(self):
        con = self.parse(["-12.34", "5.00", "0.07", "-1000.10"])
        got = [r["amount_cents"] for r in rows(con, "SELECT amount_cents FROM transactions ORDER BY source_row")]
        self.assertEqual(got, [-1234, 500, 7, -100010])

    def test_values_that_are_not_two_decimal_money_are_quarantined(self):
        con = self.parse(["N/A", "12,34", "--5.00", "7", "1.5", "0.00", "abc", "1e3"])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM rejected_rows WHERE reason='bad_amount'").fetchone()[0], 8)

    def test_stored_amounts_are_always_integer_type(self):
        con = self.parse(["-12.34", "5.00"])
        types = {r[0] for r in con.execute("SELECT typeof(amount_cents) FROM transactions")}
        self.assertEqual(types, {"integer"})


class Quarantine(unittest.TestCase):
    def test_each_failure_gets_the_right_reason_code(self):
        con = new_db()
        stage_csv_text(con, [HDR,
            "2025-01-05,SAFEWAY,-10.00,90.00",       # good
            "2025-13-40,SAFEWAY,-10.00,80.00",       # bad_date
            "2025-02-30,SAFEWAY,-10.00,70.00",       # bad_date (impossible calendar date)
            "31/02/2025,SAFEWAY,-10.00,60.00",       # bad_date (wrong format)
            "2025-01-06,,-10.00,50.00",              # missing_description
            "2025-01-07,SAFEWAY,N/A,50.00"])         # bad_amount
        got = {r["source_row"]: r["reason"] for r in rows(con, "SELECT source_row, reason FROM rejected_rows")}
        self.assertEqual(got, {2: "bad_date", 3: "bad_date", 4: "bad_date", 5: "missing_description", 6: "bad_amount"})
        self.assertEqual(con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 1)

    def test_whitespace_is_cleaned_not_rejected(self):
        con = new_db()
        stage_csv_text(con, [HDR, " 2025-01-05 ,  SAFEWAY #12  , -10.00 , 90.00 "])
        r = rows(con, "SELECT txn_date, description_raw, amount_cents FROM transactions")[0]
        self.assertEqual((r["txn_date"], r["description_raw"], r["amount_cents"]), ("2025-01-05", "SAFEWAY #12", -1000))

    def test_short_rows_do_not_crash_the_load(self):
        con = new_db()
        s = stage_csv_text(con, [HDR, "2025-01-05,SAFEWAY", "2025-01-06,SAFEWAY,-5.00,95.00"])
        self.assertEqual((s["read"], s["rejected"], s["loaded"]), (2, 1, 1))

    def test_every_staged_row_is_accounted_for_exactly_once(self):
        con = new_db()
        stage_csv_text(con, [HDR,
            "2025-01-05,SAFEWAY,-10.00,90.00", "2025-01-05,SAFEWAY,-10.00,90.00",   # duplicate
            "bad,SAFEWAY,-10.00,80.00", "2025-01-06,STARBUCKS,-5.00,85.00"])
        from scripts import common
        res = con.execute((common.SQL_DIR / "checks" / "c02_staging_accounting.sql").read_text()).fetchall()
        self.assertEqual(res, [])


class Deduplication(unittest.TestCase):
    def test_identical_rows_with_identical_balance_are_one_transaction(self):
        con = new_db()
        s = stage_csv_text(con, [HDR, "2025-01-05,SAFEWAY,-10.00,90.00", "2025-01-05,SAFEWAY,-10.00,90.00"])
        self.assertEqual((s["loaded"], s["duplicates_skipped"]), (1, 1))

    def test_genuine_repeat_purchase_has_a_different_balance_and_is_kept(self):
        con = new_db()
        s = stage_csv_text(con, [HDR, "2025-01-05,STARBUCKS,-5.00,95.00", "2025-01-05,STARBUCKS,-5.00,90.00"])
        self.assertEqual((s["loaded"], s["duplicates_skipped"]), (2, 0))

    def test_same_text_in_different_case_and_spacing_is_still_a_duplicate(self):
        con = new_db()
        s = stage_csv_text(con, [HDR, "2025-01-05,Safeway,-10.00,90.00", "2025-01-05, SAFEWAY ,-10.00,90.00"])
        self.assertEqual(s["loaded"], 1)

    def test_reloading_a_file_is_idempotent(self):
        con = new_db()
        lines = [HDR, "2025-01-05,SAFEWAY,-10.00,90.00", "2025-01-06,STARBUCKS,-5.00,85.00", "bad,X,1.00,1.00"]
        a = stage_csv_text(con, lines)
        b = stage_csv_text(con, lines)
        self.assertEqual(a, b)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 2)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM rejected_rows").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM stg_transactions").fetchone()[0], 3)


class MerchantRules(unittest.TestCase):
    def merchant_for(self, desc):
        con = new_db()
        stage_csv_text(con, [HDR, f'2025-01-05,"{desc}",-10.00,90.00'])
        return con.execute("SELECT m.name FROM transactions t JOIN merchants m USING (merchant_id)").fetchone()[0]

    def test_matching_is_case_insensitive_and_ignores_noise(self):
        self.assertEqual(self.merchant_for("pos purchase starbucks #1234 vancouver bc"), "Starbucks")

    def test_unknown_descriptions_fall_back_to_unmapped_and_are_not_lost(self):
        self.assertEqual(self.merchant_for("LUCKY NOODLE HOUSE"), "Unmapped")

    def test_most_specific_rule_wins(self):
        con = new_db()
        # '%AMAZON PRIME%' is longer (more specific) than '%AMAZON%' and must win.
        con.execute("INSERT INTO merchants (name, category_id) SELECT 'Amazon Prime', category_id FROM categories WHERE name='Subscriptions'")
        con.execute("INSERT INTO merchant_rules (pattern, merchant_id) SELECT '%AMAZON PRIME%', merchant_id FROM merchants WHERE name='Amazon Prime'")
        stage_csv_text(con, [HDR, "2025-01-05,AMAZON PRIME MEMBERSHIP,-9.99,90.00", "2025-01-06,AMAZON.CA MKTPLACE,-20.00,70.00"])
        got = [r[0] for r in con.execute("SELECT m.name FROM transactions t JOIN merchants m USING (merchant_id) ORDER BY source_row")]
        self.assertEqual(got, ["Amazon Prime", "Amazon"])

    def test_one_row_never_becomes_two_when_several_rules_match(self):
        con = new_db()
        stage_csv_text(con, [HDR, "2025-01-05,AMAZON PRIME SHELL,-9.99,90.00"])   # matches %AMAZON% and %SHELL%
        self.assertEqual(con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
