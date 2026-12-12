-- ============================================================================
-- 01_schema.sql  -  tables and indexes
--
-- Layers (decision D02):  stg_transactions (raw text, never trusted)
--                      -> transactions (typed, validated, deduplicated)
--                      -> views (analysis-ready; see 03_views.sql)
-- Rows that fail validation go to rejected_rows instead of vanishing (D05).
-- ============================================================================

PRAGMA foreign_keys = ON;   -- SQLite default is OFF and is per-connection (D07)

-- ---------- reference / dimension tables (3NF, decision D06) ----------------
CREATE TABLE IF NOT EXISTS accounts (
    account_id   INTEGER PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    account_type TEXT NOT NULL CHECK (account_type IN ('chequing', 'credit_card'))
);

-- `kind` is what keeps transfers (e.g. paying the credit card from chequing)
-- from being counted as spending twice (D09).
CREATE TABLE IF NOT EXISTS categories (
    category_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    kind        TEXT NOT NULL CHECK (kind IN ('income', 'expense', 'transfer'))
);

-- A merchant belongs to exactly one category. Category is NOT stored on the
-- transaction: it is determined by the merchant, so storing it twice would
-- break third normal form and let the two copies disagree (D06).
CREATE TABLE IF NOT EXISTS merchants (
    merchant_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    category_id INTEGER NOT NULL REFERENCES categories (category_id)
);

-- Matching rules are DATA, not code (D10): an analyst can add a row without
-- touching the pipeline. Patterns are upper-case SQL LIKE patterns; the longest
-- (most specific) matching pattern wins.
CREATE TABLE IF NOT EXISTS merchant_rules (
    rule_id     INTEGER PRIMARY KEY,
    pattern     TEXT NOT NULL UNIQUE CHECK (pattern = UPPER(pattern)),
    merchant_id INTEGER NOT NULL REFERENCES merchants (merchant_id)
);

-- ---------- staging: everything is TEXT on purpose (D02, D04) --------------
-- If a bad value were loaded into a typed column the whole load could fail.
-- Loading as text always succeeds; validation then happens in SQL where each
-- failure can be counted, explained and quarantined.
CREATE TABLE IF NOT EXISTS stg_transactions (
    stg_id          INTEGER PRIMARY KEY,
    account_id      INTEGER NOT NULL REFERENCES accounts (account_id),
    file_name       TEXT    NOT NULL,
    source_row      INTEGER NOT NULL,          -- 1-based data row in the file
    txn_date_raw    TEXT,
    description_raw TEXT,
    amount_raw      TEXT,
    balance_raw     TEXT,
    UNIQUE (file_name, source_row)
);

-- ---------- core fact table ------------------------------------------------
-- Constraints are the last line of defence: SQLite's type affinity is
-- permissive (it will happily store 'abc' in an INTEGER column), so types are
-- enforced explicitly with typeof() (D04).
CREATE TABLE IF NOT EXISTS transactions (
    txn_id          INTEGER PRIMARY KEY,
    account_id      INTEGER NOT NULL REFERENCES accounts (account_id),
    txn_date        TEXT    NOT NULL
        CHECK (txn_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
               AND date(txn_date) = txn_date),
    description_raw TEXT    NOT NULL CHECK (length(trim(description_raw)) > 0),
    -- Money is stored as whole cents in an INTEGER, signed: negative = money
    -- out of the account. Never REAL (D03).
    amount_cents    INTEGER NOT NULL
        CHECK (typeof(amount_cents) = 'integer' AND amount_cents <> 0),
    balance_cents   INTEGER
        CHECK (balance_cents IS NULL OR typeof(balance_cents) = 'integer'),
    merchant_id     INTEGER NOT NULL REFERENCES merchants (merchant_id),
    -- Natural, readable duplicate key (D08). Includes the running balance so
    -- two genuine identical purchases on the same day are not collapsed.
    dedupe_key      TEXT    NOT NULL UNIQUE,
    source_file     TEXT    NOT NULL,
    source_row      INTEGER NOT NULL,
    UNIQUE (source_file, source_row)           -- lineage: every row traces to a file line
);

-- Quarantine: rejected rows are kept with a reason code (D05).
CREATE TABLE IF NOT EXISTS rejected_rows (
    rejected_id     INTEGER PRIMARY KEY,
    file_name       TEXT    NOT NULL,
    source_row      INTEGER NOT NULL,
    reason          TEXT    NOT NULL
        CHECK (reason IN ('bad_date', 'missing_description', 'bad_amount')),
    txn_date_raw    TEXT,
    description_raw TEXT,
    amount_raw      TEXT,
    balance_raw     TEXT,
    UNIQUE (file_name, source_row)
);

-- ---------- indexes (D11) --------------------------------------------------
-- Each index exists for a named query shape and is justified by a measured
-- EXPLAIN QUERY PLAN + timing in scripts/benchmarks.py (docs/BENCHMARKS.md).
CREATE INDEX IF NOT EXISTS idx_txn_date          ON transactions (txn_date);              -- date-range scans, calendar bounds
CREATE INDEX IF NOT EXISTS idx_txn_merchant_date ON transactions (merchant_id, txn_date); -- per-merchant history (recurring charges)
CREATE INDEX IF NOT EXISTS idx_txn_account_date  ON transactions (account_id, txn_date);  -- per-account balance reconciliation
