-- ============================================================================
-- app_export/01_reset_reference.sql  -  prepare a database for a Budgeting 101 export
--
-- Run by scripts/load_app_export.py on a FRESH database, after the normal schema and
-- seed data, and before any rows are loaded (decision D27).
--
-- The seed data describes the two synthetic bank accounts: their account names, and
-- keyword rules that turn raw bank text such as 'POS PURCHASE SAFEWAY #4521' into a
-- merchant and category. An app export is different: every row already carries the
-- category the person chose in the app. So the seed accounts, merchants, rules and
-- categories are removed here, and load_app_export.py adds the app's own categories
-- plus one exact-match rule per description. 'Unmapped' and 'Uncategorized' stay, so
-- a row without a category is still kept and visible rather than dropped.
-- ============================================================================
DELETE FROM merchant_rules;
DELETE FROM merchants  WHERE name <> 'Unmapped';
DELETE FROM categories WHERE name <> 'Uncategorized';
-- Accounts with no rows would show up as gaps in check c03, so only the app's account is kept.
DELETE FROM accounts;
INSERT INTO accounts (name, account_type) VALUES ('budgeting101_app', 'chequing');
