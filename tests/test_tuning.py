"""Slow test (about 10-20 s): the z threshold in q03 really is what validation selects.

Skipped by default. Run with:   RUN_SLOW=1 python -m unittest tests.test_tuning
"""
import os
import re
import unittest

from scripts import common, tune_anomaly_threshold


@unittest.skipUnless(os.environ.get("RUN_SLOW"), "set RUN_SLOW=1 to run")
class Tuning(unittest.TestCase):
    def test_threshold_in_the_sql_file_is_the_validation_winner(self):
        result = tune_anomaly_threshold.main()
        sql = (common.SQL_DIR / "queries" / "q03_anomalies.sql").read_text(encoding="utf-8")
        z_in_file = float(re.search(r"([\d.]+) AS z\b", sql).group(1))
        self.assertEqual(z_in_file, result["best_z"])
        self.assertEqual(result["test"][1:], (0, 0))                      # no FP/FN on the held-out seed


if __name__ == "__main__":
    unittest.main()
