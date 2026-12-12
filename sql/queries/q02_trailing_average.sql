-- q02_trailing_average.sql : 3-month trailing average spend per category.
--
-- Decisions:
--  * ROWS (not RANGE) frame: the dense calendar guarantees exactly one row per
--    month per category, so "2 rows back" means "2 months back". RANGE would treat
--    ties in the ORDER BY key specially and is slower to reason about.
--  * Only FULL windows are reported (months_in_window = 3); an average of one
--    month labelled "3-month average" would be misleading.
WITH w AS (
    SELECT month, category, spend_cents,
           AVG(spend_cents) OVER win AS avg_cents,
           COUNT(*)         OVER win AS months_in_window
    FROM v_monthly_category_dense
    WINDOW win AS (PARTITION BY category ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
)
SELECT month, category,
       spend_cents / 100.0         AS spend,
       ROUND(avg_cents / 100.0, 2) AS trailing_3m_avg
FROM w
WHERE months_in_window = 3
ORDER BY month, category;
