-- severity: warning
-- Running-balance reconciliation. In a clean statement:
--     previous balance + this amount = this balance
-- A break means rows are missing between two kept rows; `delta_cents` is exactly
-- the net amount that disappeared. Here the missing rows are the quarantined ones,
-- so the deltas should add up to the quarantined amounts (evaluate.py verifies this).
-- Works only because money is INTEGER cents: with REAL the equality below would fail
-- on rows that are actually fine (see scripts/benchmarks.py, decision D03).
-- Expected result: one row per gap left by a rejected row.
WITH chain AS (
    SELECT t.txn_id, a.name AS account, t.source_file, t.source_row, t.txn_date,
           t.amount_cents, t.balance_cents,
           LAG(t.balance_cents) OVER (PARTITION BY t.account_id ORDER BY t.txn_date, t.source_row) AS prev_balance
    FROM transactions t
    JOIN accounts a ON a.account_id = t.account_id
    WHERE t.balance_cents IS NOT NULL
)
SELECT account, source_file, source_row, txn_date,
       prev_balance + amount_cents AS expected_balance_cents,
       balance_cents               AS actual_balance_cents,
       balance_cents - (prev_balance + amount_cents) AS delta_cents
FROM chain
WHERE prev_balance IS NOT NULL
  AND prev_balance + amount_cents <> balance_cents
ORDER BY account, txn_date, source_row;
