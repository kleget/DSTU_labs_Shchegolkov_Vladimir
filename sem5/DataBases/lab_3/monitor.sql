\set ON_ERROR_STOP on
-- Имя таблицы в pg_stat_user_indexes хранится в relname.
SELECT relname, indexrelname, idx_scan, pg_size_pretty(pg_relation_size(indexrelid)) AS size
FROM pg_stat_user_indexes
WHERE schemaname = 'public'
ORDER BY pg_relation_size(indexrelid) DESC;

-- Ноль означает отсутствие зарегистрированных сканирований за период статистики.
SELECT relname, indexrelname FROM pg_stat_user_indexes
WHERE schemaname = 'public' AND idx_scan = 0;

-- Таблицы, у которых нет ни одного индекса помимо первичного ключа.
SELECT t.relname FROM pg_stat_user_tables AS t
WHERE t.schemaname = 'public' AND NOT EXISTS (
    SELECT 1 FROM pg_index AS i WHERE i.indrelid = t.relid AND NOT i.indisprimary
)
ORDER BY t.relname;
