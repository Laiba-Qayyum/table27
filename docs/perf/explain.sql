-- Index justification. Run against a scratch database (it TRUNCATEs):
--   docker compose exec -T postgres psql -U table27 -d table27_test -f - < docs/perf/explain.sql
-- Each query is shown with its index, then inside a transaction where the index is
-- dropped and rolled back, so the schema is unchanged afterwards.
\timing off
SET client_min_messages = warning;
TRUNCATE tickets, payments, webhook_events, bookings, venue_tables, venues, refresh_tokens, audit_logs, users CASCADE;

-- 200 venues x 50 tables = 10,000 tables; 5,000 users; 400,000 bookings, of which
-- only ~1% are live (held or confirmed). That is the realistic shape after a few events.
INSERT INTO venues (id, slug, name, area, description, event_starts_at)
SELECT gen_random_uuid(), 'v' || g, 'Venue ' || g, 'Area', 'Synthetic', now()
FROM generate_series(1, 200) g;
INSERT INTO venue_tables (id, venue_id, label, capacity, price_cents, zone, x, y)
SELECT gen_random_uuid(), v.id, 'T' || g, 4, 100000, 'Main', g % 100, g % 100
FROM venues v CROSS JOIN generate_series(1, 50) g;
INSERT INTO users (id, email, password_hash, role)
SELECT gen_random_uuid(), 'user' || g || '@example.com', 'x', 'user' FROM generate_series(1, 5000) g;

CREATE TEMP TABLE t AS SELECT id, row_number() OVER () AS n FROM venue_tables;
CREATE TEMP TABLE u AS SELECT id, row_number() OVER () AS n FROM users;
-- History: expired/cancelled/refunded (not active, so the unique index allows many per table).
INSERT INTO bookings (id, user_id, table_id, status, amount_cents, hold_expires_at, created_at, updated_at)
SELECT gen_random_uuid(), u.id, t.id,
       (ARRAY['expired','cancelled','refunded']::booking_status[])[1 + g % 3],
       100000, now() - interval '1 day', now() - interval '1 day', now()
FROM generate_series(1, 396000) g
JOIN t ON t.n = 1 + g % 10000
JOIN u ON u.n = 1 + g % 5000;
-- Live: one active booking on 4,000 different tables (half held, half confirmed).
INSERT INTO bookings (id, user_id, table_id, status, amount_cents, hold_expires_at, created_at, updated_at)
SELECT gen_random_uuid(), u.id, t.id,
       (CASE WHEN g % 2 = 0 THEN 'held' ELSE 'confirmed' END)::booking_status,
       100000, now() + interval '5 minutes', now(), now()
FROM generate_series(1, 4000) g
JOIN t ON t.n = g
JOIN u ON u.n = 1 + g % 5000;
ANALYZE;

SELECT count(*) AS bookings, count(*) FILTER (WHERE status IN ('held','confirmed')) AS live FROM bookings;

\echo '=== Q1 availability: live booking per table of one venue (uq_bookings_one_active_per_table)'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT vt.id, b.status FROM venue_tables vt
LEFT JOIN bookings b ON b.table_id = vt.id
  AND (b.status = 'confirmed' OR (b.status = 'held' AND b.hold_expires_at > now()))
WHERE vt.venue_id = (SELECT id FROM venues WHERE slug = 'v7') ORDER BY vt.label;
BEGIN; DROP INDEX uq_bookings_one_active_per_table;
\echo '--- Q1 without the partial unique index'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT vt.id, b.status FROM venue_tables vt
LEFT JOIN bookings b ON b.table_id = vt.id
  AND (b.status = 'confirmed' OR (b.status = 'held' AND b.hold_expires_at > now()))
WHERE vt.venue_id = (SELECT id FROM venues WHERE slug = 'v7') ORDER BY vt.label;
ROLLBACK;

\echo '=== Q2 per-user hold limit: count live holds of one user (ix_bookings_user_status)'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT count(*) FROM bookings
WHERE user_id = (SELECT id FROM users WHERE email = 'user42@example.com')
  AND status = 'held' AND hold_expires_at > now();
BEGIN; DROP INDEX ix_bookings_user_status;
\echo '--- Q2 without ix_bookings_user_status'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT count(*) FROM bookings
WHERE user_id = (SELECT id FROM users WHERE email = 'user42@example.com')
  AND status = 'held' AND hold_expires_at > now();
ROLLBACK;

\echo '=== Q3 expiry sweeper: stale holds (ix_bookings_held_expiry, partial)'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT id FROM bookings WHERE status = 'held' AND hold_expires_at <= now() + interval '10 minutes'
ORDER BY hold_expires_at LIMIT 500 FOR UPDATE SKIP LOCKED;
BEGIN; DROP INDEX ix_bookings_held_expiry;
\echo '--- Q3 without ix_bookings_held_expiry'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT id FROM bookings WHERE status = 'held' AND hold_expires_at <= now() + interval '10 minutes'
ORDER BY hold_expires_at LIMIT 500 FOR UPDATE SKIP LOCKED;
ROLLBACK;

\echo '=== Index sizes'
SELECT indexrelname AS index, pg_size_pretty(pg_relation_size(indexrelid)) AS size
FROM pg_stat_user_indexes WHERE relname = 'bookings' ORDER BY 1;
