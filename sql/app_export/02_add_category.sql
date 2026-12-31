-- app_export/02_add_category.sql  (params: :name, :kind)  -  one category from the app export.
-- The kind comes from the sign of the category's amounts (money in = income), see load_app_export.py.
INSERT INTO categories (name, kind) VALUES (:name, :kind)
ON CONFLICT (name) DO NOTHING;
