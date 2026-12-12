-- q07_savings_rate.sql : income, spending and savings rate by month.
--
-- Decisions:
--  * Income = rows whose category kind is 'income'; spend = kind 'expense'. Card
--    payments are kind 'transfer' and appear in neither, so money moving between
--    your own accounts is never counted as spending or income (D09).
--  * The 3-month rate is SUM(saved) / SUM(income) over the window, NOT the average of
--    three monthly percentages. Averaging ratios gives every month equal weight
--    regardless of income; summing first weights each month by its size (the same
--    reason a weighted average differs from a mean of rates).
SELECT month,
       income_cents / 100.0                                   AS income,
       spend_cents  / 100.0                                   AS spend,
       (income_cents - spend_cents) / 100.0                   AS saved,
       CASE WHEN income_cents = 0 THEN NULL
            ELSE ROUND(100.0 * (income_cents - spend_cents) / income_cents, 1) END AS savings_rate_pct,
       ROUND(100.0 * SUM(income_cents - spend_cents) OVER win
             / NULLIF(SUM(income_cents) OVER win, 0), 1)      AS trailing_3m_savings_rate_pct
FROM v_monthly_totals
WINDOW win AS (ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
ORDER BY month;
