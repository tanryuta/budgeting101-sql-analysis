-- q03_anomalies.sql : months where a category's spend is unusually high.
--
-- A month is flagged when it is a statistical outlier against the PRIOR months only.
--
-- Decisions (D19-D20, D23):
--  * Baseline = the previous 6 months; the frame ends at "1 PRECEDING", so the month
--    being judged is never part of its own baseline. Including it would let a spike
--    inflate the mean and variance it is compared against and hide itself. This is
--    the same discipline as keeping a test set out of training (D19).
--  * Two passes to avoid MASKING (D23). Pass 1 flags outliers with the plain
--    baseline. Pass 2 recomputes the baseline WITHOUT the months pass 1 flagged. Without
--    this, one big spike inflates the next six months' variance and a second spike
--    sails through (measured in docs/EVALUATION.md: it cost one of three planted
--    spikes). One refinement pass is a deliberate stopping point; more passes add
--    complexity for diminishing returns.
--  * SAMPLE variance (n-1), not population variance. With only ~6 points the
--    population formula systematically underestimates spread and over-flags.
--  * The test is (x-mean)^2 > z^2 * variance rather than |x-mean| > z * stddev. It is
--    the same test but needs no SQRT(), which not every SQLite build ships (D20).
--  * Noise guards: at least 4 clean months of history, at least 3 of them with
--    spending (rare categories such as Travel are not flagged just for being rare),
--    and an excess of at least $100 (a jump from $2 to $9 is not news).
WITH params AS (SELECT 4 AS min_history, 3 AS min_active_months, 4.5 AS z, 10000 AS min_excess_cents),  -- z chosen on validation seeds, not on the reported dataset (D24)
d AS (SELECT month, category, spend_cents FROM v_monthly_category_dense),
p1 AS (
    SELECT month, category, spend_cents,
           COUNT(*)                             OVER win AS n,
           SUM(spend_cents > 0)                 OVER win AS active,
           AVG(spend_cents)                     OVER win AS mean_p,
           AVG(1.0 * spend_cents * spend_cents) OVER win AS msq_p
    FROM d
    WINDOW win AS (PARTITION BY category ORDER BY month ROWS BETWEEN 6 PRECEDING AND 1 PRECEDING)
), f1 AS (
    SELECT p1.month, p1.category, p1.spend_cents,
           CASE WHEN n >= p.min_history AND active >= p.min_active_months
                 AND spend_cents - mean_p >= p.min_excess_cents
                 AND (spend_cents - mean_p) * (spend_cents - mean_p)
                     > p.z * p.z * (msq_p - mean_p * mean_p) * n / (n - 1.0)
                THEN 1 ELSE 0 END AS flag1
    FROM p1, params p
), p2 AS (
    SELECT month, category, spend_cents,
           SUM(flag1 = 0)                                            OVER win AS n,
           SUM(flag1 = 0 AND spend_cents > 0)                        OVER win AS active,
           AVG(CASE WHEN flag1 = 0 THEN spend_cents END)             OVER win AS mean_c,
           AVG(CASE WHEN flag1 = 0 THEN 1.0 * spend_cents * spend_cents END) OVER win AS msq_c
    FROM f1
    WINDOW win AS (PARTITION BY category ORDER BY month ROWS BETWEEN 6 PRECEDING AND 1 PRECEDING)
)
SELECT month, category,
       spend_cents / 100.0                          AS spend,
       ROUND(mean_c / 100.0, 2)                     AS baseline_mean,
       ROUND((spend_cents - mean_c) / 100.0, 2)     AS excess,
       CASE WHEN n >= p.min_history AND active >= p.min_active_months
             AND spend_cents - mean_c >= p.min_excess_cents
             AND (spend_cents - mean_c) * (spend_cents - mean_c)
                 > p.z * p.z * (msq_c - mean_c * mean_c) * n / (n - 1.0)
            THEN 1 ELSE 0 END                       AS is_anomaly
FROM p2, params p
ORDER BY month, category;
