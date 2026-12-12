-- Step 1 of the load (params: :file_name). Copy every row that fails validation
-- into rejected_rows together with WHY it failed (D05). INSERT OR REPLACE makes
-- re-running a load idempotent.
INSERT OR REPLACE INTO rejected_rows
    (file_name, source_row, reason, txn_date_raw, description_raw, amount_raw, balance_raw)
SELECT file_name, source_row, reject_reason,
       txn_date_raw, description_raw, amount_raw, balance_raw
FROM v_stg_parsed
WHERE file_name = :file_name
  AND reject_reason IS NOT NULL;
