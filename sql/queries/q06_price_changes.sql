-- q06_price_changes.sql : "subscription creep": fixed charges that stepped up or down.
--
-- A clean step is: two identical months, then a different amount that STAYS the same
-- the following month (prev2 = prev1 <> now = next). Requiring the new level to hold
-- avoids reporting every wobble in variable bills (electricity) as a price change.
WITH mm AS (
    SELECT merchant, month, SUM(spend_cents) AS amt,
           CAST(SUBSTR(month, 1, 4) AS INTEGER) * 12 + CAST(SUBSTR(month, 6, 2) AS INTEGER) AS mi
    FROM v_transactions
    WHERE kind = 'expense'
    GROUP BY merchant, month
    HAVING COUNT(*) = 1 AND SUM(spend_cents) > 0
), w AS (
    SELECT merchant, month, mi, amt,
           LAG(amt, 1)  OVER win AS prev1,  LAG(mi, 1) OVER win AS prev1_mi,
           LAG(amt, 2)  OVER win AS prev2,  LAG(mi, 2) OVER win AS prev2_mi,
           LEAD(amt, 1) OVER win AS next1,  LEAD(mi, 1) OVER win AS next1_mi
    FROM mm
    WINDOW win AS (PARTITION BY merchant ORDER BY mi)
)
SELECT merchant,
       month                                   AS change_month,
       prev1 / 100.0                           AS old_amount,
       amt   / 100.0                           AS new_amount,
       ROUND(100.0 * (amt - prev1) / prev1, 1) AS pct_change
FROM w
WHERE prev1_mi = mi - 1 AND prev2_mi = mi - 2 AND next1_mi = mi + 1
  AND prev2 = prev1 AND amt <> prev1 AND next1 = amt
ORDER BY change_month, merchant;
