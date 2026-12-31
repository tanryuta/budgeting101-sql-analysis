-- app_export/03_add_merchant.sql  (params: :description, :category)
-- Each description in the export becomes a merchant in the category the app gave it.
INSERT INTO merchants (name, category_id)
SELECT :description, category_id FROM categories WHERE name = :category;
