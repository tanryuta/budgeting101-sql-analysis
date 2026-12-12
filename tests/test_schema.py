"""The constraints are the last line of defence: bad data must be REJECTED, not stored."""
import sqlite3
import unittest

from tests.helpers import add_txn, new_db


class SchemaConstraints(unittest.TestCase):
    def setUp(self):
        self.con = new_db()

    def test_impossible_calendar_date_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            add_txn(self.con, "2025-02-30", -500)

    def test_wrong_date_shape_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            add_txn(self.con, "02/03/2025", -500)

    def test_zero_amount_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            add_txn(self.con, "2025-01-05", 0)

    def test_float_amount_is_rejected_money_must_be_integer_cents(self):
        # SQLite would happily store 12.5 in an INTEGER column; the typeof() CHECK stops it.
        with self.assertRaises(sqlite3.IntegrityError):
            add_txn(self.con, "2025-01-05", 12.5)

    def test_text_amount_that_is_not_a_number_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            add_txn(self.con, "2025-01-05", "abc")

    def test_blank_description_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            add_txn(self.con, "2025-01-05", -500, desc="   ")

    def test_foreign_keys_are_enforced(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO transactions (account_id, txn_date, description_raw, amount_cents, merchant_id,"
                " dedupe_key, source_file, source_row) VALUES (999, '2025-01-05', 'x', -100, 1, 'k', 'f', 1)")

    def test_duplicate_dedupe_key_is_rejected(self):
        insert = ("INSERT INTO transactions (account_id, txn_date, description_raw, amount_cents, merchant_id,"
                  " dedupe_key, source_file, source_row) VALUES (1, '2025-01-05', 'x', -100, 1, 'same-key', 'f.csv', ?)")
        self.con.execute(insert, (1,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(insert, (2,))      # different source row, same dedupe key

    def test_rule_patterns_must_be_upper_case(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("INSERT INTO merchant_rules (pattern, merchant_id) VALUES ('%lower%', 1)")

    def test_category_kind_is_restricted(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("INSERT INTO categories (name, kind) VALUES ('Bad', 'other')")

    def test_reference_data_load_is_idempotent(self):
        from scripts import common
        before = self.con.execute("SELECT COUNT(*) FROM merchants").fetchone()[0]
        common.run_script(self.con, "seed", "reference_data.sql")
        after = self.con.execute("SELECT COUNT(*) FROM merchants").fetchone()[0]
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
