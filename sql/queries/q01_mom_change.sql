-- q01_mom_change.sql : month-over-month change in spending, per category.
--
-- Decisions:
--  * Reads v_monthly_category_dense (zero-filled calendar), so LAG() always looks at
--    the previous CALENDAR month, never at "the previous month that had data" (D13).
--  * Percentage change is undefined when last month was 0; we label it 'new'
--    instead of dividing by zero or reporting a misleading 0% / infinity (D17).
--  * LAG is a single ordered pass over the data, O(n log n) for the sort, versus the
--    O(n^2) self-join people often write for the same result (D18).
WITH w AS (
    SELECT month, category, spend_cents,
           LAG(spend_cents) OVER (PARTITION BY category ORDER BY month) AS prev_cents
    FROM v_monthly_category_dense
)
SELECT month,
       category,
       spend_cents / 100.0      AS spend,
       prev_cents  / 100.0      AS prev_spend,
       CASE WHEN prev_cents IS NULL                  THEN NULL
            WHEN prev_cents = 0 AND spend_cents > 0  THEN NULL
            WHEN prev_cents = 0                      THEN 0.0
            ELSE ROUND(100.0 * (spend_cents - prev_cents) / prev_cents, 1)
       END                      AS pct_change,
       CASE WHEN prev_cents IS NULL                  THEN 'first month'
            WHEN prev_cents = 0 AND spend_cents > 0  THEN 'new'
            WHEN spend_cents = 0 AND prev_cents > 0  THEN 'stopped'
            WHEN spend_cents > prev_cents            THEN 'up'
            WHEN spend_cents < prev_cents            THEN 'down'
            ELSE 'flat'
       END                      AS direction
FROM w
ORDER BY month, category;
