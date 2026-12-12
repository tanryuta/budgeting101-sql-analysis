-- q05_recurring_charges.sql : detect subscriptions and other fixed monthly charges.
--
-- Technique: "gaps and islands". A merchant's monthly charges form a RUN while each
-- month follows the previous one and the amount stays within a tolerance. A run
-- starts whenever either condition breaks. A running SUM of those "run starts" gives
-- every row a run id; grouping by (merchant, run id) then summarises each run.
--
-- Decisions:
--  * Only merchant-months with exactly ONE charge are candidates; a merchant used
--    several times a month (coffee) is habit, not a subscription (D21).
--  * Tolerance 15% of the previous amount: wide enough to survive a price rise
--    (a streaming plan going from 16.99 to 18.99 is +11.8%) without splitting the
--    run, narrow enough to reject random purchases. Price rises are reported
--    separately in q06 (D21).
--  * Gap tolerance: ONE missing month does not end a run (mi - prev_mi <= 2). In the
--    synthetic data, quarantined corrupt rows removed some subscription charges; the
--    reconciliation check (c04) proves those months were lost data, not cancelled
--    subscriptions. Treating them as cancellations would be a false conclusion (D22).
--  * Stability filter: a run is kept only if (max - min) <= 20% of its average. The
--    step rule above compares neighbours only, so random amounts can chain together;
--    this run-level test rejects them (a random grocery run fails, a fixed fee passes).
--  * Month arithmetic uses an integer month index (year*12 + month), so December ->
--    January is "next month" without date parsing in the hot path.
--  * Single pass: O(n log n); no self-joins.
--  * status is 'active' if the run reaches the last or second-last month of data.
WITH params AS (SELECT 0.15 AS tol, 4 AS min_run, 0.20 AS max_range),
mm AS (
    SELECT merchant, month,
           SUM(spend_cents) AS amt,
           CAST(SUBSTR(month, 1, 4) AS INTEGER) * 12 + CAST(SUBSTR(month, 6, 2) AS INTEGER) AS mi
    FROM v_transactions
    WHERE kind = 'expense'
    GROUP BY merchant, month
    HAVING COUNT(*) = 1 AND SUM(spend_cents) > 0
), lagged AS (
    SELECT mm.*,
           LAG(mi)  OVER w AS prev_mi,
           LAG(amt) OVER w AS prev_amt
    FROM mm
    WINDOW w AS (PARTITION BY merchant ORDER BY mi)
), flagged AS (
    SELECT l.*,
           CASE WHEN mi - prev_mi <= 2 AND ABS(amt - prev_amt) <= p.tol * prev_amt THEN 0 ELSE 1 END AS new_run
    FROM lagged l, params p
), runs AS (
    SELECT f.*,
           SUM(new_run) OVER (PARTITION BY merchant ORDER BY mi
                              ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS run_id
    FROM flagged f
)
SELECT merchant,
       MIN(month)                       AS first_month,
       MAX(month)                       AS last_month,
       COUNT(*)                         AS months_observed,
       MAX(mi) - MIN(mi) + 1            AS span_months,
       ROUND(AVG(amt) / 100.0, 2)       AS avg_amount,
       CASE WHEN MAX(mi) >= (SELECT CAST(SUBSTR(MAX(month), 1, 4) AS INTEGER) * 12
                                    + CAST(SUBSTR(MAX(month), 6, 2) AS INTEGER) - 1
                             FROM v_calendar_months)
            THEN 'active' ELSE 'ended' END AS status
FROM runs
GROUP BY merchant, run_id
HAVING COUNT(*) >= (SELECT min_run FROM params)
   AND MAX(amt) - MIN(amt) <= (SELECT max_range FROM params) * AVG(amt)
ORDER BY merchant, first_month;
