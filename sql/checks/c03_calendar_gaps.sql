-- severity: warning
-- Months with NO transactions for an account usually mean a missing export, not a
-- month where nothing happened. Expected result: zero rows.
SELECT a.name AS account, cm.month
FROM accounts a
CROSS JOIN v_calendar_months cm
LEFT JOIN transactions t
       ON t.account_id = a.account_id AND SUBSTR(t.txn_date, 1, 7) = cm.month
GROUP BY a.name, cm.month
HAVING COUNT(t.txn_id) = 0
ORDER BY a.name, cm.month;
