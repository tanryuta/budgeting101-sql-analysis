"""Why money is stored as integer cents (decision D03), demonstrated rather than asserted."""
import unittest

from scripts import benchmarks


class FloatingPointVsIntegerCents(unittest.TestCase):
    def test_ten_dimes_do_not_equal_a_dollar_in_floating_point(self):
        # A running total, exactly how a balance column accumulates. (Python 3.12's built-in
        # sum() uses compensated summation and would hide the error, so add in a loop.)
        total = 0.0
        for _ in range(10):
            total += 0.1
        self.assertNotEqual(total, 1.0)
        cents = 0
        for _ in range(10):
            cents += 10
        self.assertEqual(cents, 100)                           # the same thing in whole cents: exact

    def test_classic_binary_representation_error(self):
        self.assertNotEqual(0.1 + 0.2, 0.3)
        self.assertEqual(10 + 20, 30)

    def test_balance_reconciliation_fails_on_real_but_never_on_integer(self):
        result = benchmarks.bench_money(n=20_000)
        self.assertGreater(result["real_equality_failures"], 0)       # REAL: some perfectly good rows fail
        self.assertEqual(result["integer_equality_failures"], 0)      # INTEGER cents: exact
        self.assertGreater(result["float_sum_error_dollars"], 0.0)


if __name__ == "__main__":
    unittest.main()
