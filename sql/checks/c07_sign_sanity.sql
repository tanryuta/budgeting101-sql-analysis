-- severity: warning
-- Sign sanity: income should arrive as money IN (positive). A negative amount at an
-- income merchant is a reversal or a mis-mapped rule. Expected result: zero rows.
SELECT txn_id, account, txn_date, merchant, amount_cents / 100.0 AS amount
FROM v_transactions
WHERE kind = 'income' AND amount_cents < 0;
