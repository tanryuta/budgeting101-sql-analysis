-- ============================================================================
-- reference_data.sql  -  accounts, categories, merchants and matching rules
--
-- INSERT OR IGNORE makes this file safe to run repeatedly (idempotent, D14).
-- To teach the pipeline a new merchant: add a merchant row and a rule row.
-- Rules are upper-case LIKE patterns matched against the UPPER-cased
-- description; when several match, the LONGEST pattern wins (see
-- sql/load/02_transactions.sql).
-- ============================================================================
INSERT OR IGNORE INTO accounts (name, account_type) VALUES
    ('chequing',    'chequing'),
    ('credit_card', 'credit_card');

INSERT OR IGNORE INTO categories (name, kind) VALUES
    ('Income',        'income'),
    ('Housing',       'expense'),
    ('Utilities',     'expense'),
    ('Groceries',     'expense'),
    ('Dining',        'expense'),
    ('Transport',     'expense'),
    ('Subscriptions', 'expense'),
    ('Entertainment', 'expense'),
    ('Health',        'expense'),
    ('Shopping',      'expense'),
    ('Travel',        'expense'),
    ('Transfer',      'transfer'),
    ('Uncategorized', 'expense');   -- unmapped merchants stay visible as spend, never silently dropped

WITH v(name, cat) AS (VALUES
    ('Acme Corp Payroll',     'Income'),
    ('Landlord Rent',         'Housing'),
    ('BC Hydro',              'Utilities'),
    ('Rogers',                'Utilities'),
    ('Telus Internet',        'Utilities'),
    ('GoodLife Fitness',      'Health'),
    ('ICBC Insurance',        'Transport'),
    ('Credit Card Payment',   'Transfer'),
    ('Safeway',               'Groceries'),
    ('Save-On-Foods',         'Groceries'),
    ('Costco',                'Groceries'),
    ('Starbucks',             'Dining'),
    ('DoorDash',              'Dining'),
    ('A&W',                   'Dining'),
    ('Shell',                 'Transport'),
    ('Compass Transit',       'Transport'),
    ('Uber',                  'Transport'),
    ('Netflix',               'Subscriptions'),
    ('Spotify',               'Subscriptions'),
    ('Apple iCloud',          'Subscriptions'),
    ('Disney Plus',           'Subscriptions'),
    ('Cineplex',              'Entertainment'),
    ('Steam',                 'Entertainment'),
    ('Shoppers Drug Mart',    'Health'),
    ('West End Dental',       'Health'),
    ('Amazon',                'Shopping'),
    ('Winners',               'Shopping'),
    ('IKEA',                  'Shopping'),
    ('Best Buy',              'Shopping'),
    ('Canadian Tire',         'Shopping'),
    ('Air Canada',            'Travel'),
    ('Airbnb',                'Travel'),
    ('Unmapped',              'Uncategorized'))
INSERT OR IGNORE INTO merchants (name, category_id)
SELECT v.name, c.category_id FROM v JOIN categories c ON c.name = v.cat;

WITH r(pattern, merchant) AS (VALUES
    ('%PAYROLL%',            'Acme Corp Payroll'),
    ('%RENT E-TRANSFER%',    'Landlord Rent'),
    ('%BC HYDRO%',           'BC Hydro'),
    ('%ROGERS%',             'Rogers'),
    ('%TELUS%',              'Telus Internet'),
    ('%GOODLIFE%',           'GoodLife Fitness'),
    ('%ICBC%',               'ICBC Insurance'),
    ('%VISA PAYMENT%',       'Credit Card Payment'),
    ('%PAYMENT RECEIVED%',   'Credit Card Payment'),
    ('%SAFEWAY%',            'Safeway'),
    ('%SAVE ON FOODS%',      'Save-On-Foods'),
    ('%COSTCO%',             'Costco'),
    ('%STARBUCKS%',          'Starbucks'),
    ('%DOORDASH%',           'DoorDash'),
    ('%A&W%',                'A&W'),
    ('%SHELL%',              'Shell'),
    ('%COMPASS%',            'Compass Transit'),
    ('%UBER%',               'Uber'),
    ('%NETFLIX%',            'Netflix'),
    ('%SPOTIFY%',            'Spotify'),
    ('%ICLOUD%',             'Apple iCloud'),
    ('%DISNEY%',             'Disney Plus'),
    ('%CINEPLEX%',           'Cineplex'),
    ('%STEAM%',              'Steam'),
    ('%SHOPPERS%',           'Shoppers Drug Mart'),
    ('%DENTAL%',             'West End Dental'),
    ('%AMAZON%',             'Amazon'),
    ('%WINNERS%',            'Winners'),
    ('%IKEA%',               'IKEA'),
    ('%BEST BUY%',           'Best Buy'),
    ('%CANADIAN TIRE%',      'Canadian Tire'),
    ('%AIR CANADA%',         'Air Canada'),
    ('%AIRBNB%',             'Airbnb'))
INSERT OR IGNORE INTO merchant_rules (pattern, merchant_id)
SELECT r.pattern, m.merchant_id FROM r JOIN merchants m ON m.name = r.merchant;
