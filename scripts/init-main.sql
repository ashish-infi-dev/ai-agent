-- Extensions required for monitoring and analysis
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

-- Demo SaaS schema (intentionally missing some indexes)
CREATE TABLE users (
    id          BIGSERIAL PRIMARY KEY,
    email       VARCHAR(255) NOT NULL,
    name        VARCHAR(255) NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE orders (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES users(id),
    status      VARCHAR(50) NOT NULL DEFAULT 'pending',
    total_cents INTEGER NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE order_items (
    id          BIGSERIAL PRIMARY KEY,
    order_id    BIGINT NOT NULL REFERENCES orders(id),
    product_name VARCHAR(255) NOT NULL,
    quantity    INTEGER NOT NULL,
    price_cents INTEGER NOT NULL
);

-- Only a primary key index exists; several useful indexes are missing on purpose
CREATE INDEX idx_users_email ON users(email);
