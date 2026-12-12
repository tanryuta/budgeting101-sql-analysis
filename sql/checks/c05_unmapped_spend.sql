-- severity: info
-- Rule backlog: which descriptions fell through to 'Unmapped', ranked by money.
-- Adding a rule for the top rows is the highest-value cleaning work left.
SELECT t.description_raw          AS description,
       COUNT(*)                   AS transactions,
       SUM(-t.amount_cents) / 100.0 AS spend,
       ROUND(100.0 * SUM(-t.amount_cents) / (SELECT SUM(spend_cents) FROM v_transactions), 1) AS pct_of_all_spend
FROM transactions t
JOIN merchants m ON m.merchant_id = t.merchant_id
WHERE m.name = 'Unmapped'
GROUP BY UPPER(TRIM(t.description_raw))
ORDER BY spend DESC
LIMIT 15;
