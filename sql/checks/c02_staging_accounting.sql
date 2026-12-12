-- severity: error
-- Row accounting identity: every staged row must be accounted for EXACTLY once:
--     staged = rejected + duplicates_skipped + loaded
-- "duplicates_skipped" is computed here independently of the loader (ROW_NUMBER over
-- the dedupe key across ALL files), then compared with what is actually in
-- `transactions`. Two different methods agreeing is the point of the check.
-- Expected result: zero rows (a row appears only if the books do not balance).
WITH valid AS (
    SELECT file_name, source_row, dedupe_key,
           ROW_NUMBER() OVER (PARTITION BY dedupe_key ORDER BY file_name, source_row) AS rn
    FROM v_stg_parsed
    WHERE reject_reason IS NULL
), per_file AS (
    SELECT s.file_name,
           COUNT(*) AS staged,
           (SELECT COUNT(*) FROM v_stg_parsed p WHERE p.file_name = s.file_name AND p.reject_reason IS NOT NULL) AS rejected,
           (SELECT COUNT(*) FROM valid v WHERE v.file_name = s.file_name AND v.rn > 1)  AS duplicates,
           (SELECT COUNT(*) FROM transactions t WHERE t.source_file = s.file_name)      AS loaded,
           (SELECT COUNT(*) FROM rejected_rows r WHERE r.file_name = s.file_name)       AS in_quarantine
    FROM stg_transactions s
    GROUP BY s.file_name
)
SELECT file_name, staged, rejected, duplicates, loaded, in_quarantine
FROM per_file
WHERE staged <> rejected + duplicates + loaded
   OR rejected <> in_quarantine;
