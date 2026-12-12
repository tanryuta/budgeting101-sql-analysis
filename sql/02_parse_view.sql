-- ============================================================================
-- 02_parse_view.sql  -  validation and typing of raw staging rows
--
-- All parsing lives in ONE view so the loader, the quarantine step and the
-- data-quality checks cannot disagree about what "valid" means (D05).
--
-- Money is parsed WITHOUT floating point (D03): a string such as '-12.34' is
-- validated against the exact shape  [-]digits '.' two-digits  and converted by
-- deleting the dot and casting to INTEGER  ->  -1234.  Doing CAST(x AS REAL)*100
-- would introduce binary rounding error before the value is even stored.
-- Anything that does not match the strict shape is quarantined, not "fixed".
-- ============================================================================
DROP VIEW IF EXISTS v_stg_parsed;
CREATE VIEW v_stg_parsed AS
WITH t AS (
    SELECT stg_id, account_id, file_name, source_row,
           txn_date_raw, description_raw, amount_raw, balance_raw,
           TRIM(COALESCE(txn_date_raw,    '')) AS d,
           TRIM(COALESCE(description_raw, '')) AS descr,
           TRIM(COALESCE(amount_raw,      '')) AS a,
           TRIM(COALESCE(balance_raw,     '')) AS b
    FROM stg_transactions
), u AS (                       -- strip ONE leading minus sign
    SELECT t.*,
           CASE WHEN a LIKE '-%' THEN SUBSTR(a, 2) ELSE a END AS ua,
           CASE WHEN b LIKE '-%' THEN SUBSTR(b, 2) ELSE b END AS ub
    FROM t
), f AS (
    SELECT u.*,
           -- date(d) = d rejects impossible calendar dates ('2025-02-30'); SQLite
           -- normalises them to a different string, so the equality fails.
           COALESCE(d GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND date(d) = d, 0) AS date_ok,
           COALESCE(ua GLOB '[0-9]*.[0-9][0-9]' AND ua NOT GLOB '*[^0-9.]*'
                    AND LENGTH(ua) - LENGTH(REPLACE(ua, '.', '')) = 1, 0)                  AS amount_fmt_ok,
           COALESCE(ub GLOB '[0-9]*.[0-9][0-9]' AND ub NOT GLOB '*[^0-9.]*'
                    AND LENGTH(ub) - LENGTH(REPLACE(ub, '.', '')) = 1, 0)                  AS balance_ok
    FROM u
)
SELECT stg_id, account_id, file_name, source_row,
       txn_date_raw, description_raw, amount_raw, balance_raw,
       d     AS txn_date,
       descr AS description,
       CASE WHEN amount_fmt_ok THEN CAST(REPLACE(a, '.', '') AS INTEGER) END AS amount_cents,
       CASE WHEN balance_ok    THEN CAST(REPLACE(b, '.', '') AS INTEGER) END AS balance_cents,
       CASE WHEN NOT date_ok                                          THEN 'bad_date'
            WHEN descr = ''                                           THEN 'missing_description'
            WHEN NOT amount_fmt_ok OR CAST(REPLACE(a, '.', '') AS INTEGER) = 0 THEN 'bad_amount'
       END AS reject_reason,
       account_id || '|' || d || '|' || LOWER(descr) || '|' ||
           CASE WHEN amount_fmt_ok THEN CAST(REPLACE(a, '.', '') AS INTEGER) ELSE '' END || '|' ||
           CASE WHEN balance_ok    THEN CAST(REPLACE(b, '.', '') AS INTEGER) ELSE '' END AS dedupe_key,
       -- the "naive" key, without the balance; used only by evaluate.py to show
       -- what the balance buys us (D08)
       account_id || '|' || d || '|' || LOWER(descr) || '|' ||
           CASE WHEN amount_fmt_ok THEN CAST(REPLACE(a, '.', '') AS INTEGER) ELSE '' END AS naive_key
FROM f;
