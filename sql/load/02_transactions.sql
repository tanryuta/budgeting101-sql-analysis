-- Step 2 of the load (params: :file_name). Insert valid rows into the core table.
--
--  * Merchant resolution (D10): join every row to every matching rule, then keep
--    ONE rule per row with ROW_NUMBER(), ordered by pattern length (most
--    specific first) and rule_id (deterministic tie-break). Rows matching no rule
--    fall back to the 'Unmapped' merchant, so nothing is lost or guessed.
--  * Deduplication (D08): ON CONFLICT (dedupe_key) DO NOTHING skips ONLY rows that
--    repeat an existing key. Unlike INSERT OR IGNORE it does NOT swallow other
--    constraint violations (a CHECK failure still raises an error).
--  * `WHERE true` is required by SQLite to disambiguate INSERT ... SELECT ... ON CONFLICT.
WITH valid AS (
    SELECT * FROM v_stg_parsed
    WHERE file_name = :file_name AND reject_reason IS NULL
), matched AS (
    SELECT v.stg_id,
           r.merchant_id,
           ROW_NUMBER() OVER (PARTITION BY v.stg_id
                              ORDER BY LENGTH(r.pattern) DESC, r.rule_id) AS rn
    FROM valid v
    JOIN merchant_rules r ON UPPER(v.description) LIKE r.pattern
)
INSERT INTO transactions
    (account_id, txn_date, description_raw, amount_cents, balance_cents,
     merchant_id, dedupe_key, source_file, source_row)
SELECT v.account_id, v.txn_date, v.description, v.amount_cents, v.balance_cents,
       COALESCE(m.merchant_id, (SELECT merchant_id FROM merchants WHERE name = 'Unmapped')),
       v.dedupe_key, v.file_name, v.source_row
FROM valid v
LEFT JOIN matched m ON m.stg_id = v.stg_id AND m.rn = 1
WHERE true
ORDER BY v.source_row
ON CONFLICT (dedupe_key) DO NOTHING;
