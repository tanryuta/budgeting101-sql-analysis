-- severity: info
-- Rows that look identical on date + description + amount but were KEPT because their
-- running balances differ, i.e. genuine repeat purchases. Shown for review so the
-- dedupe rule's behaviour is auditable instead of a black box (D08).
SELECT t.txn_date, t.description_raw AS description, t.amount_cents / 100.0 AS amount,
       COUNT(*) AS kept_rows
FROM transactions t
GROUP BY t.account_id, t.txn_date, LOWER(t.description_raw), t.amount_cents
HAVING COUNT(*) > 1
ORDER BY t.txn_date;
