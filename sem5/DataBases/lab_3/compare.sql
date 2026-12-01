\set ON_ERROR_STOP on
\pset pager off
-- Копия живёт до выхода из psql. У неё нет индексов из остальных упражнений.
CREATE TEMP TABLE ride_sample AS SELECT * FROM rides ORDER BY started_at;
ANALYZE ride_sample;
\echo Таблица ride_sample готова. Найди все поездки с 12 до 13 часов 1 февраля 2025.
\prompt 'Введи свой SELECT одной строкой и нажми Enter: ' query
-- Команду отправляет \g ниже. Убираем завершающую точку с запятой из ввода.
SELECT regexp_replace(:'query', ';[[:space:]]*$', '') AS query \gset

-- В каждом опыте первый запуск прогревает кеш, второй выводит план.
\echo 1. Без индекса
EXPLAIN (ANALYZE, BUFFERS) :query
\g /dev/null
\g

\echo 2. B-tree
CREATE INDEX sample_time_btree ON ride_sample (started_at);
EXPLAIN (ANALYZE, BUFFERS) :query
\g /dev/null
\g
SELECT pg_size_pretty(pg_relation_size('sample_time_btree')) AS btree_size;
DROP INDEX sample_time_btree;

\echo 3. BRIN
CREATE INDEX sample_time_brin ON ride_sample USING brin (started_at)
WITH (pages_per_range = 128);
EXPLAIN (ANALYZE, BUFFERS) :query
\g /dev/null
\g
SELECT pg_size_pretty(pg_relation_size('sample_time_brin')) AS brin_size;
