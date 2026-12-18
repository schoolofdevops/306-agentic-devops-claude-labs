ALTER TABLE orders ADD COLUMN IF NOT EXISTS customer_note TEXT;
CREATE INDEX IF NOT EXISTS orders_product_id_idx ON orders (product_id);
