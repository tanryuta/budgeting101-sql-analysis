-- severity: error
-- Every transaction must point at a real account and merchant. The FOREIGN KEY
-- constraints already enforce this when foreign_keys=ON; this check is a second,
-- independent layer in case a database was ever written with enforcement off.
-- Expected result: zero rows.
SELECT t.txn_id, 'missing account'  AS problem FROM transactions t LEFT JOIN accounts  a ON a.account_id  = t.account_id  WHERE a.account_id  IS NULL
UNION ALL
SELECT t.txn_id, 'missing merchant' AS problem FROM transactions t LEFT JOIN merchants m ON m.merchant_id = t.merchant_id WHERE m.merchant_id IS NULL
UNION ALL
SELECT m.merchant_id, 'merchant without category' FROM merchants m LEFT JOIN categories c ON c.category_id = m.category_id WHERE c.category_id IS NULL;
