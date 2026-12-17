-- Throwaway data for Module 5. Nothing here is real: 1,240 orders over the last 14 days.
-- Loaded by labs/m5/setup.sh as the owner, into the m5-db container (database "northstar").
CREATE TABLE orders (
    id SERIAL PRIMARY KEY,
    product_id VARCHAR(50) NOT NULL,
    quantity INTEGER NOT NULL,
    status VARCHAR(20) DEFAULT 'pending',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Deterministic: the same 1,240 rows on every reset. 23 are pending, 42 failed, the rest completed.
INSERT INTO orders (product_id, quantity, status, created_at, updated_at)
SELECT 'PROD-' || lpad(((i * 7) % 20 + 1)::text, 3, '0'),
       (i % 5) + 1,
       CASE WHEN i % 53 = 0 THEN 'pending'
            WHEN i % 30 = 7 THEN 'failed'
            ELSE 'completed' END,
       now() - make_interval(mins => (1240 - i) * 16),
       now() - make_interval(mins => (1240 - i) * 16)
FROM generate_series(1, 1240) AS i;

-- The agent's identity: it can read the orders, and nothing else.
CREATE ROLE northstar_agent LOGIN PASSWORD :'agent_password';
ALTER ROLE northstar_agent SET default_transaction_read_only = on;
GRANT CONNECT ON DATABASE northstar TO northstar_agent;
GRANT USAGE ON SCHEMA public TO northstar_agent;
GRANT SELECT ON orders TO northstar_agent;
