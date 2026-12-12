-- q08_share_of_income.sql : each category's spending as a % of that month's income.
-- (The same view the Budgeting 101 app shows as "% of income".)
-- NULLIF turns a zero-income month into NULL instead of a divide-by-zero error.
SELECT d.month, d.category,
       d.spend_cents / 100.0                                        AS spend,
       ROUND(100.0 * d.spend_cents / NULLIF(t.income_cents, 0), 1)  AS pct_of_income
FROM v_monthly_category_dense d
JOIN v_monthly_totals t ON t.month = d.month
ORDER BY d.month, d.spend_cents DESC, d.category;
