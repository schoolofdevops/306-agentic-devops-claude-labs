CREATE TABLE IF NOT EXISTS orders (
    id          SERIAL PRIMARY KEY,
    product_id  VARCHAR(50)  NOT NULL,
    quantity    INTEGER      NOT NULL,
    status      VARCHAR(20)  NOT NULL DEFAULT 'pending',
    created_at  TIMESTAMP    NOT NULL DEFAULT now(),
    updated_at  TIMESTAMP    NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS products_cache (
    id          VARCHAR(50) PRIMARY KEY,
    name        VARCHAR(200),
    price       NUMERIC(10, 2),
    last_synced TIMESTAMP
);
