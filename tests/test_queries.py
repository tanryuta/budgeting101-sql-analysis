"""Each analysis query is checked on a tiny dataset whose correct answer is worked out by hand.

The tests also pin down the specific mistakes the design decisions are meant to prevent
(see docs/DECISIONS.md): comparing non-adjacent months, look-ahead, double counting
transfers, averaging ratios, and so on.
"""
import unittest

from scripts import common
from tests.helpers import add_txn, new_db, rows, run_query_file

SPEND = lambda dollars: -int(round(dollars * 100))


def monthly(con, merchant, amounts_by_month, day="10", account="credit_card"):
    """amounts_by_month: {'2025-01': 100.0, ...} in dollars of spending."""
    for month, dollars in amounts_by_month.items():
        add_txn(con, f"{month}-{day}", SPEND(dollars), merchant, account)


def months(n, start=(2025, 1)):
    y, m = start
    out = []
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


class CalendarAndMoM(unittest.TestCase):
    def test_empty_months_are_present_so_lag_compares_adjacent_months(self):
        con = new_db()
        add_txn(con, "2025-01-10", SPEND(100), "Safeway")
        add_txn(con, "2025-03-10", SPEND(50), "Safeway")
        cal = [r["month"] for r in rows(con, "SELECT month FROM v_calendar_months")]
        self.assertEqual(cal, ["2025-01", "2025-02", "2025-03"])
        mom = {r["month"]: r for r in run_query_file(con, "q01_mom_change") if r["category"] == "Groceries"}
        self.assertEqual(mom["2025-02"]["direction"], "stopped")
        self.assertEqual(mom["2025-02"]["pct_change"], -100.0)
        # March is compared with February (0), NOT with January (100): it is 'new', not '-50%'.
        self.assertEqual(mom["2025-03"]["direction"], "new")
        self.assertIsNone(mom["2025-03"]["pct_change"])

    def test_percent_change_values(self):
        con = new_db()
        monthly(con, "Safeway", {"2025-01": 100, "2025-02": 150, "2025-03": 120})
        mom = {r["month"]: r["pct_change"] for r in run_query_file(con, "q01_mom_change") if r["category"] == "Groceries"}
        self.assertIsNone(mom["2025-01"])
        self.assertEqual(mom["2025-02"], 50.0)
        self.assertEqual(mom["2025-03"], -20.0)

    def test_year_boundary_is_adjacent(self):
        con = new_db()
        monthly(con, "Safeway", {"2025-12": 100, "2026-01": 110})
        mom = {r["month"]: r["pct_change"] for r in run_query_file(con, "q01_mom_change") if r["category"] == "Groceries"}
        self.assertEqual(mom["2026-01"], 10.0)

    def test_trailing_average_only_reports_full_windows(self):
        con = new_db()
        monthly(con, "Safeway", dict(zip(months(4), [100, 200, 300, 400])))
        got = {r["month"]: r["trailing_3m_avg"] for r in run_query_file(con, "q02_trailing_average") if r["category"] == "Groceries"}
        self.assertEqual(got, {"2025-03": 200.0, "2025-04": 300.0})


class Money(unittest.TestCase):
    def test_transfers_and_income_are_not_spending(self):
        con = new_db()
        add_txn(con, "2025-01-01", 400000, "Acme Corp Payroll")
        add_txn(con, "2025-01-05", SPEND(100), "Safeway", "credit_card")
        add_txn(con, "2025-01-25", SPEND(100), "Credit Card Payment", "chequing")      # pays the card
        add_txn(con, "2025-01-25", 10000, "Credit Card Payment", "credit_card")
        t = rows(con, "SELECT * FROM v_monthly_totals")[0]
        self.assertEqual((t["income_cents"], t["spend_cents"]), (400000, 10000))

    def test_a_transfer_with_only_one_leg_present_is_still_not_spending(self):
        """The two legs of a card payment cancel each other ONLY if both statements are loaded and
        post in the same month. Excluding transfers by category kind is what makes the result
        correct when one leg is missing or late (decision D09)."""
        con = new_db()
        add_txn(con, "2025-01-05", SPEND(100), "Safeway", "credit_card")            # the real spending
        add_txn(con, "2025-01-25", SPEND(100), "Credit Card Payment", "chequing")   # card statement not loaded
        self.assertEqual(rows(con, "SELECT spend_cents FROM v_monthly_totals")[0]["spend_cents"], 10000)

    def test_refund_nets_against_the_purchase(self):
        con = new_db()
        add_txn(con, "2025-01-05", SPEND(50), "Amazon", "credit_card")
        add_txn(con, "2025-01-09", 5000, "Amazon", "credit_card")
        self.assertEqual(rows(con, "SELECT spend_cents FROM v_monthly_totals")[0]["spend_cents"], 0)

    def test_savings_rate_is_weighted_not_an_average_of_percentages(self):
        con = new_db()
        # income 4000/4000/2000; spend 3000/2000/2000  ->  monthly rates 25%, 50%, 0%
        for month, inc, sp in (("2025-01", 4000, 3000), ("2025-02", 4000, 2000), ("2025-03", 2000, 2000)):
            add_txn(con, f"{month}-01", int(inc * 100), "Acme Corp Payroll")
            add_txn(con, f"{month}-05", SPEND(sp), "Safeway", "credit_card")
        r = {x["month"]: x for x in run_query_file(con, "q07_savings_rate")}
        self.assertEqual([r[m]["savings_rate_pct"] for m in months(3)], [25.0, 50.0, 0.0])
        # weighted: saved 3000 of 10000 income = 30.0, while the mean of the three rates would be 25.0
        self.assertEqual(r["2025-03"]["trailing_3m_savings_rate_pct"], 30.0)

    def test_share_of_income(self):
        con = new_db()
        add_txn(con, "2025-01-01", 400000, "Acme Corp Payroll")
        add_txn(con, "2025-01-05", SPEND(1000), "Safeway", "credit_card")
        r = [x for x in run_query_file(con, "q08_share_of_income") if x["category"] == "Groceries"][0]
        self.assertEqual(r["pct_of_income"], 25.0)


class Anomalies(unittest.TestCase):
    BASE = [100, 102, 98, 101, 99, 100]

    def flagged(self, con):
        return {r["month"] for r in run_query_file(con, "q03_anomalies") if r["category"] == "Groceries" and r["is_anomaly"]}

    def test_spike_after_stable_history_is_flagged(self):
        con = new_db()
        monthly(con, "Safeway", dict(zip(months(7), self.BASE + [600])))
        self.assertEqual(self.flagged(con), {"2025-07"})

    def test_a_later_spike_cannot_change_earlier_results(self):
        """No look-ahead: results for months 1-7 must be identical with or without month 8."""
        a, b = new_db(), new_db()
        monthly(a, "Safeway", dict(zip(months(7), self.BASE + [600])))
        monthly(b, "Safeway", dict(zip(months(8), self.BASE + [600, 5000])))
        early = lambda con: [(r["month"], r["is_anomaly"], r["baseline_mean"]) for r in run_query_file(con, "q03_anomalies")
                             if r["category"] == "Groceries" and r["month"] <= "2025-07"]
        self.assertEqual(early(a), early(b))

    def test_second_spike_is_not_masked_by_the_first(self):
        con = new_db()
        monthly(con, "Safeway", dict(zip(months(9), self.BASE + [600, 100, 600])))
        self.assertEqual(self.flagged(con), {"2025-07", "2025-09"})

    def test_small_jumps_below_the_dollar_floor_are_ignored(self):
        con = new_db()
        monthly(con, "Safeway", dict(zip(months(7), [10, 10, 10, 10, 10, 10, 60])))     # +$50 only
        self.assertEqual(self.flagged(con), set())

    def test_rare_categories_are_not_flagged_for_being_rare(self):
        con = new_db()
        add_txn(con, "2025-01-10", SPEND(50), "Safeway", "credit_card")          # just to create months
        for m in months(7)[1:]:
            add_txn(con, f"{m}-10", SPEND(50), "Safeway", "credit_card")
        add_txn(con, "2025-07-12", SPEND(1000), "Airbnb", "credit_card")          # first-ever Travel spend
        travel = [r for r in run_query_file(con, "q03_anomalies") if r["category"] == "Travel" and r["is_anomaly"]]
        self.assertEqual(travel, [])


class Merchants(unittest.TestCase):
    def test_pareto_cumulative_share_and_cutoff(self):
        con = new_db()
        add_txn(con, "2025-01-05", SPEND(60), "Safeway", "credit_card")
        add_txn(con, "2025-01-06", SPEND(30), "Starbucks", "credit_card")
        add_txn(con, "2025-01-07", SPEND(10), "Shell", "credit_card")
        add_txn(con, "2025-01-01", 400000, "Acme Corp Payroll")                       # income: excluded
        add_txn(con, "2025-01-25", SPEND(500), "Credit Card Payment", "chequing")     # transfer: excluded
        r = run_query_file(con, "q04_pareto_merchants")
        self.assertEqual([x["merchant"] for x in r], ["Safeway", "Starbucks", "Shell"])
        self.assertEqual([x["cumulative_pct"] for x in r], [60.0, 90.0, 100.0])
        self.assertEqual([x["in_top_80_pct"] for x in r], [1, 1, 0])

    def test_recurring_detection(self):
        con = new_db()
        ms = months(8)
        monthly(con, "Netflix", {m: 16.99 for m in ms if m != "2025-03"})          # one missing month
        monthly(con, "Spotify", dict(zip(ms, [5, 40, 9, 80, 12, 60, 7, 33])))       # random amounts
        monthly(con, "Disney Plus", {m: 11.99 for m in ms[:2]})                     # only 2 months
        for m in ms:                                                                # habit, not subscription
            for d in ("03", "09", "17"):
                add_txn(con, f"{m}-{d}", SPEND(6), "Starbucks", "credit_card")
        monthly(con, "Telus Internet", {m: 75 for m in ms[:5]})                     # stops before the end
        r = {x["merchant"]: x for x in run_query_file(con, "q05_recurring_charges")}
        self.assertEqual(set(r), {"Netflix", "Telus Internet"})
        self.assertEqual((r["Netflix"]["months_observed"], r["Netflix"]["span_months"]), (7, 8))
        self.assertEqual(r["Netflix"]["status"], "active")
        self.assertEqual(r["Telus Internet"]["status"], "ended")

    def test_price_change_detects_a_clean_step_but_not_a_wobbling_bill(self):
        con = new_db()
        ms = months(6)
        monthly(con, "Netflix", dict(zip(ms, [16.99] * 3 + [18.99] * 3)))
        monthly(con, "BC Hydro", dict(zip(ms, [60, 65, 58, 70, 62, 66])), account="chequing")
        r = run_query_file(con, "q06_price_changes")
        self.assertEqual([(x["merchant"], x["change_month"], x["pct_change"]) for x in r], [("Netflix", "2025-04", 11.8)])


class Forecast(unittest.TestCase):
    def test_backtest_errors_match_hand_calculation(self):
        con = new_db()
        values = [100] * 12 + [120, 100]                     # months 13 and 14 are scored
        monthly(con, "Safeway", dict(zip(months(14), values)))
        r = {x["method"]: x for x in run_query_file(con, "q09_forecast_backtest")}
        self.assertEqual({k: v["months_scored"] for k, v in r.items()}, {"naive": 2, "trailing_3m": 2, "seasonal_naive": 2})
        # m13: all three forecast 100 -> error 20.  m14: naive 120 (err 20), trailing 106.67 (err 6.67), seasonal 100 (err 0)
        self.assertEqual(r["naive"]["mae_dollars"], 20.00)
        self.assertEqual(r["trailing_3m"]["mae_dollars"], 13.33)
        self.assertEqual(r["seasonal_naive"]["mae_dollars"], 10.00)
        self.assertEqual(list(r)[0], "seasonal_naive")        # ordered best-first


class DataQualityChecks(unittest.TestCase):
    def check(self, con, name):
        return rows(con, (common.SQL_DIR / "checks" / f"{name}.sql").read_text(encoding="utf-8"))

    def test_reconciliation_is_clean_then_reports_exactly_the_missing_amount(self):
        con = new_db()
        add_txn(con, "2025-01-01", -1000, "Safeway", balance=99000)
        add_txn(con, "2025-01-02", -2000, "Safeway", balance=97000)
        add_txn(con, "2025-01-03", -500, "Safeway", balance=96500)
        self.assertEqual(self.check(con, "c04_balance_reconciliation"), [])
        con.execute("DELETE FROM transactions WHERE amount_cents = -2000")      # a row goes missing
        r = self.check(con, "c04_balance_reconciliation")
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["delta_cents"], -2000)

    def test_negative_income_is_flagged(self):
        con = new_db()
        add_txn(con, "2025-01-01", -400000, "Acme Corp Payroll")
        self.assertEqual(len(self.check(con, "c07_sign_sanity")), 1)

    def test_missing_month_for_an_account_is_flagged(self):
        con = new_db()
        add_txn(con, "2025-01-05", -100, "Safeway", "chequing")
        add_txn(con, "2025-03-05", -100, "Safeway", "chequing")
        add_txn(con, "2025-02-05", -100, "Safeway", "credit_card")       # keeps February in the calendar
        gaps = {(r["account"], r["month"]) for r in self.check(con, "c03_calendar_gaps")}
        self.assertIn(("chequing", "2025-02"), gaps)
        self.assertNotIn(("credit_card", "2025-02"), gaps)

    def test_kept_repeat_purchases_are_listed_for_review(self):
        con = new_db()
        add_txn(con, "2025-01-05", -500, "Starbucks", balance=9500, desc="STARBUCKS")
        add_txn(con, "2025-01-05", -500, "Starbucks", balance=9000, desc="STARBUCKS")
        self.assertEqual(self.check(con, "c06_possible_duplicates")[0]["kept_rows"], 2)


if __name__ == "__main__":
    unittest.main()
