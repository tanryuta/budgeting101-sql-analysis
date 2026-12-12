-- q09_forecast_backtest.sql : which simple forecast of NEXT month's total spend works best?
--
-- Three baselines are scored on every month where all three exist:
--   naive          = last month
--   trailing_3m    = mean of the previous 3 months
--   seasonal_naive = the same month one year earlier
--
-- Decisions:
--  * Each forecast uses ONLY earlier months (LAG offsets and a frame that ends at
--    "1 PRECEDING"), so the evaluation has no look-ahead; the time-series version of
--    keeping the test set out of training (D19). Shuffled/random splits would leak
--    the future into the past.
--  * Same evaluation months for every method, otherwise the average errors are not
--    comparable.
--  * MAE (in dollars) and MAPE (relative error) are both reported; a method can look
--    good on one and bad on the other.
--  * Simple baselines first: any fancier model has to beat these to justify itself.
WITH m AS (
    SELECT month, spend_cents AS actual FROM v_monthly_totals
), f AS (
    SELECT month, actual,
           LAG(actual, 1)  OVER win AS naive,
           LAG(actual, 12) OVER win AS seasonal_naive,
           AVG(actual) OVER (ORDER BY month ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS trailing_3m,
           COUNT(*)    OVER (ORDER BY month ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS n3
    FROM m
    WINDOW win AS (ORDER BY month)
), e AS (
    SELECT month, actual, 'naive' AS method, naive AS fc FROM f WHERE seasonal_naive IS NOT NULL AND n3 = 3
    UNION ALL
    SELECT month, actual, 'trailing_3m', trailing_3m FROM f WHERE seasonal_naive IS NOT NULL AND n3 = 3
    UNION ALL
    SELECT month, actual, 'seasonal_naive', seasonal_naive FROM f WHERE seasonal_naive IS NOT NULL AND n3 = 3
)
SELECT method,
       COUNT(*)                                          AS months_scored,
       ROUND(AVG(ABS(actual - fc)) / 100.0, 2)           AS mae_dollars,
       ROUND(100.0 * AVG(ABS(actual - fc) * 1.0 / actual), 1) AS mape_pct
FROM e
GROUP BY method
ORDER BY mae_dollars;
