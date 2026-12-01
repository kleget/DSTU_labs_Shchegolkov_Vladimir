\set ON_ERROR_STOP on
\pset pager off
-- B-tree и Hash. Один самокат, один запрос, один подходящий индекс за раз.
BEGIN;
DROP INDEX IF EXISTS rides_scooter_hash;
CREATE INDEX rides_scooter_btree ON rides (scooter_id);
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM rides WHERE scooter_id = 42;
DROP INDEX rides_scooter_btree;
CREATE INDEX rides_scooter_hash ON rides USING hash (scooter_id);
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM rides WHERE scooter_id = 42;
COMMIT;

-- GIN ищет самокаты по элементу массива тегов.
CREATE INDEX IF NOT EXISTS scooters_tags_gin ON scooters USING gin (tags);
EXPLAIN (ANALYZE, BUFFERS)
SELECT id FROM scooters WHERE tags @> ARRAY['амортизатор'];

-- GiST для полнотекстового поиска. «Подвеска» найдёт и форму «подвеской».
CREATE INDEX IF NOT EXISTS scooters_description_gist ON scooters
USING gist (to_tsvector('russian', description));
ANALYZE scooters;
EXPLAIN (ANALYZE, BUFFERS)
SELECT id FROM scooters
WHERE to_tsvector('russian', description) @@ plainto_tsquery('russian', 'подвеска');

-- Частичный. В индексе только незавершённые поездки.
CREATE INDEX IF NOT EXISTS rides_open_user ON rides (user_id) WHERE finished_at IS NULL;
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM rides WHERE user_id = 9999 AND finished_at IS NULL;

-- Составной. Сравни поиск по первому ключу, по двум и только по второму.
CREATE INDEX IF NOT EXISTS rides_user_time ON rides (user_id, started_at);
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM rides WHERE user_id = 42;
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM rides WHERE user_id = 42 AND started_at >= timestamp '2025-03-01';
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM rides WHERE started_at >= timestamp '2025-03-01';

-- По выражению. Запрос использует то же преобразование, что и индекс.
CREATE INDEX IF NOT EXISTS users_lower_email ON users (lower(email));
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM users WHERE lower(email) = 'rider42@example.test';

-- Уникальный. PostgreSQL проверяет уникальность email при каждой записи.
CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique ON users (email);
EXPLAIN (ANALYZE, BUFFERS)
SELECT id FROM users WHERE email = 'Rider42@example.test';

-- Покрывающий. Ищем по description, а ответ id уже лежит в INCLUDE.
CREATE INDEX IF NOT EXISTS scooters_description_cover ON scooters (description) INCLUDE (id);
EXPLAIN (ANALYZE, BUFFERS)
SELECT id FROM scooters WHERE description = 'Самокат с усиленной подвеской';
