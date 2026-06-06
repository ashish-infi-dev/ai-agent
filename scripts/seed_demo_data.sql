-- Seed realistic volume so missing indexes cause slow queries
INSERT INTO users (email, name, created_at)
SELECT
    'user' || g || '@example.com',
    'User ' || g,
    NOW() - (random() * INTERVAL '365 days')
FROM generate_series(1, 50000) AS g;

INSERT INTO orders (user_id, status, total_cents, created_at)
SELECT
    (random() * 49999 + 1)::bigint,
    (ARRAY['pending', 'paid', 'shipped', 'cancelled'])[floor(random() * 4 + 1)::int],
    (random() * 50000 + 500)::int,
    NOW() - (random() * INTERVAL '180 days')
FROM generate_series(1, 200000) AS g;

INSERT INTO order_items (order_id, product_name, quantity, price_cents)
SELECT
    (random() * 199999 + 1)::bigint,
    'Product ' || (floor(random() * 1000))::int,
    (floor(random() * 5) + 1)::int,
    (random() * 5000 + 100)::int
FROM generate_series(1, 500000) AS g;

ANALYZE users;
ANALYZE orders;
ANALYZE order_items;

-- Warm pg_stat_statements with intentionally slow queries
SET pg_stat_statements.track = 'all';

-- Slow query 1: filter orders by user_id without index (seq scan)
SELECT COUNT(*) FROM orders WHERE user_id = 12345;

-- Slow query 2: filter by status without index
SELECT id, total_cents FROM orders WHERE status = 'pending' ORDER BY created_at DESC LIMIT 50;

-- Slow query 3: join without index on order_items.order_id
SELECT o.id, o.total_cents, COUNT(oi.id)
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
WHERE o.user_id = 9999
GROUP BY o.id, o.total_cents;
