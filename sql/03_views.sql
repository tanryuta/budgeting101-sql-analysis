-- ============================================================================
-- 03_views.sql  -  analysis-ready views
--
-- Views (not copied tables) so there is one definition of "spend" and it cannot
-- drift out of date (D12). SQLite has no materialised views; at this size the
-- cost is negligible and benchmarks/ shows where it stops being so.
-- ============================================================================

-- Flat, readable fact view. Sign convention (D03/D09):
--   amount_cents : signed, negative = money out of that account
--   spend_cents  : positive number for expenses; refunds come out NEGATIVE so
--                  they net against the purchase. Transfers and income -> 0.
DROP VIEW IF EXISTS v_transactions;
CREATE VIEW v_transactions AS
SELECT t.txn_id,
       a.name                       AS account,
       t.txn_date,
       SUBSTR(t.txn_date, 1, 7)     AS month,                 -- 'YYYY-MM' sorts correctly as text
       m.name                       AS merchant,
       c.name                       AS category,
       c.kind                       AS kind,
       t.amount_cents,
       CASE WHEN c.kind = 'expense' THEN -t.amount_cents ELSE 0 END AS spend_cents,
       CASE WHEN c.kind = 'income'  THEN  t.amount_cents ELSE 0 END AS income_cents,
       t.description_raw,
       t.source_file,
       t.source_row
FROM transactions t
JOIN accounts   a ON a.account_id  = t.account_id
JOIN merchants  m ON m.merchant_id = t.merchant_id
JOIN categories c ON c.category_id = m.category_id;

-- Every calendar month between the first and last transaction, including months
-- with no activity. Needed so LAG() compares CONSECUTIVE months; a plain GROUP BY
-- silently skips empty months and LAG would then compare March to January (D13).
DROP VIEW IF EXISTS v_calendar_months;
CREATE VIEW v_calendar_months AS
WITH RECURSIVE bounds AS (
    SELECT MIN(SUBSTR(txn_date, 1, 7)) AS first_m, MAX(SUBSTR(txn_date, 1, 7)) AS last_m
    FROM transactions
), cal(m) AS (
    SELECT first_m FROM bounds
    UNION ALL
    SELECT SUBSTR(date(m || '-01', '+1 month'), 1, 7) FROM cal, bounds WHERE m < bounds.last_m
)
SELECT m AS month FROM cal WHERE m IS NOT NULL;

DROP VIEW IF EXISTS v_monthly_totals;
CREATE VIEW v_monthly_totals AS
SELECT cm.month,
       COALESCE(SUM(v.income_cents), 0) AS income_cents,
       COALESCE(SUM(v.spend_cents),  0) AS spend_cents
FROM v_calendar_months cm
LEFT JOIN v_transactions v ON v.month = cm.month
GROUP BY cm.month;

-- Zero-filled month x expense-category grid (dense), so "no spending" is a
-- real 0 and not a missing row.
DROP VIEW IF EXISTS v_monthly_category_dense;
CREATE VIEW v_monthly_category_dense AS
SELECT cm.month,
       c.name                  AS category,
       COALESCE(SUM(v.spend_cents), 0) AS spend_cents,
       COUNT(v.txn_id)         AS txn_count
FROM v_calendar_months cm
CROSS JOIN categories c
LEFT JOIN v_transactions v ON v.month = cm.month AND v.category = c.name
WHERE c.kind = 'expense'
GROUP BY cm.month, c.name;
