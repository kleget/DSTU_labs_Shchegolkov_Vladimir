\set ON_ERROR_STOP on
BEGIN;
\ir tariffs.sql

CREATE TABLE IF NOT EXISTS users (
    id integer PRIMARY KEY,
    email text NOT NULL
);

CREATE TABLE IF NOT EXISTS scooters (
    id integer PRIMARY KEY,
    tags text[] NOT NULL,
    description text NOT NULL
);

CREATE TABLE IF NOT EXISTS rides (
    id integer PRIMARY KEY,
    user_id integer NOT NULL REFERENCES users,
    scooter_id integer NOT NULL REFERENCES scooters,
    tariff_name text NOT NULL REFERENCES tariffs,
    started_at timestamp NOT NULL,
    finished_at timestamp CHECK (finished_at >= started_at)
);

INSERT INTO tariffs VALUES ('Базовый', 5), ('Комфорт', 8)
ON CONFLICT (name) DO NOTHING;

INSERT INTO users
SELECT n, 'Rider' || n || '@example.test'
FROM generate_series(1, 10000) AS numbers(n)
ON CONFLICT (id) DO NOTHING;

INSERT INTO scooters
SELECT n,
       CASE WHEN n % 50 = 0 THEN ARRAY['GPS', 'амортизатор'] ELSE ARRAY['GPS'] END,
       CASE WHEN n % 50 = 0 THEN 'Самокат с усиленной подвеской' ELSE 'Городской самокат' END
FROM generate_series(1, 5000) AS numbers(n)
ON CONFLICT (id) DO NOTHING;

-- Одна поездка в минуту. Последние 50 поездок ещё идут.
WITH schedule AS (
    SELECT n, timestamp '2025-01-01' + (n - 1) * interval '1 minute' AS started_at
    FROM generate_series(1, 180000) AS numbers(n)
)
INSERT INTO rides (id, user_id, scooter_id, tariff_name, started_at, finished_at)
SELECT n, 1 + (n - 1) % 10000, 1 + (n - 1) % 5000,
       CASE WHEN n % 3 = 0 THEN 'Комфорт' ELSE 'Базовый' END,
       started_at,
       CASE WHEN n <= 179950 THEN started_at + (5 + n % 35) * interval '1 minute' END
FROM schedule
ORDER BY n
ON CONFLICT (id) DO NOTHING;
COMMIT;

VACUUM (ANALYZE) users, scooters, rides;
SELECT count(*) AS trips, min(started_at) AS first_trip, max(started_at) AS last_trip
FROM rides;
