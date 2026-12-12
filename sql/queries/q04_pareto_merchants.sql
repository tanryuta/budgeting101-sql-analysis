-- q04_pareto_merchants.sql : which merchants make up 80% of spending?
--
-- Decisions:
--  * Cumulative share uses ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW and a
--    deterministic ORDER BY (spend, merchant). The default frame is RANGE, which
--    gives tied merchants the same running total and makes the cut-off ambiguous.
--  * Sorting descending and taking merchants until 80% is reached is a GREEDY
--    choice, and it is optimal here: no smaller set of merchants can cover 80%
--    (exchange argument: swapping a chosen merchant for a smaller one never helps).
--  * `cum_share - share < 0.8` keeps the merchant that CROSSES the threshold.
--  * Transfers and income are excluded (kind = 'expense') so paying the card is not
--    counted as a "merchant" (D09). Unmapped spend is shown as one 'Unmapped' row.
WITH m AS (
    SELECT merchant, category, SUM(spend_cents) AS spend_cents
    FROM v_transactions
    WHERE kind = 'expense'
    GROUP BY merchant, category
    HAVING SUM(spend_cents) > 0
), r AS (
    SELECT merchant, category, spend_cents,
           1.0 * spend_cents / SUM(spend_cents) OVER ()                       AS share,
           1.0 * SUM(spend_cents) OVER (ORDER BY spend_cents DESC, merchant
                                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
               / SUM(spend_cents) OVER ()                                     AS cum_share,
           ROW_NUMBER() OVER (ORDER BY spend_cents DESC, merchant)            AS rank
    FROM m
)
SELECT rank, merchant, category,
       spend_cents / 100.0               AS spend,
       ROUND(100 * share, 1)             AS pct_of_spend,
       ROUND(100 * cum_share, 1)         AS cumulative_pct,
       CASE WHEN cum_share - share < 0.8 THEN 1 ELSE 0 END AS in_top_80_pct
FROM r
ORDER BY rank;
