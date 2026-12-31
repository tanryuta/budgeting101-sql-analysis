-- app_export/04_add_rule.sql  (params: :description)
-- One exact-match rule per description: the pattern is the description with no % wildcards,
-- so it matches that description and nothing else. UPPER() runs in SQL so the pattern is
-- upper-cased the same way sql/load/02_transactions.sql upper-cases descriptions (SQLite's
-- UPPER only changes ASCII letters; Python's upper() would also change letters like é).
INSERT INTO merchant_rules (pattern, merchant_id)
SELECT UPPER(:description), merchant_id FROM merchants WHERE name = :description;
