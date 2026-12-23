-- Эталонный SQL-скрипт ЛР №8 для PostgreSQL с установленным расширением TimescaleDB.
-- Предметная область: телеметрия аренды самокатов (scooter_labs).
-- Примечание: lab_8/timeseries_db.py при старте автоматически проверяет наличие TimescaleDB;
-- если расширение установлено, применяется схема ниже, а если его нет (например, в Postgres.app),
-- включается совместимый режим на встроенных партициях PostgreSQL и MATERIALIZED VIEW.

-- 1. Включение расширения TimescaleDB
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Проверка установленного расширения (в официальной схеме имя представления — hypertables):
-- SELECT * FROM timescaledb_information.hypertables;

-- 2. Обычная таблица телеметрии самокатов (для сравнения производительности на Этапе 5)
CREATE TABLE IF NOT EXISTS scooter_telemetry_regular (
    time timestamptz NOT NULL,
    scooter_id integer NOT NULL,
    battery_pct double precision NOT NULL CHECK (battery_pct >= 0 AND battery_pct <= 100),
    speed_kmh double precision NOT NULL CHECK (speed_kmh >= 0)
);

-- 3. Гипертаблица телеметрии самокатов TimescaleDB
CREATE TABLE IF NOT EXISTS scooter_telemetry (
    time timestamptz NOT NULL,
    scooter_id integer NOT NULL,
    battery_pct double precision NOT NULL CHECK (battery_pct >= 0 AND battery_pct <= 100),
    speed_kmh double precision NOT NULL CHECK (speed_kmh >= 0)
);

SELECT create_hypertable(
    'scooter_telemetry',
    'time',
    if_not_exists => TRUE,
    chunk_time_interval => INTERVAL '1 day'
);

CREATE INDEX IF NOT EXISTS idx_scooter_telemetry_scooter_time
    ON scooter_telemetry (scooter_id, time DESC);

-- 4. Непрерывный агрегат (Continuous Aggregate) почасовой статистики
CREATE MATERIALIZED VIEW IF NOT EXISTS telemetry_hourly_cagg
WITH (timescaledb.continuous) AS
SELECT
    time_bucket('1 hour', time) AS bucket,
    scooter_id,
    round(avg(battery_pct)::numeric, 2) AS avg_battery,
    round(avg(speed_kmh)::numeric, 2) AS avg_speed,
    count(*) AS samples
FROM scooter_telemetry
GROUP BY bucket, scooter_id
WITH NO DATA;

-- Пример политики автоматического обновления непрерывного агрегата и удаления старых чанков:
-- SELECT add_continuous_aggregate_policy('telemetry_hourly_cagg',
--     start_offset => INTERVAL '3 days',
--     end_offset   => INTERVAL '1 hour',
--     schedule_interval => INTERVAL '1 hour',
--     if_not_exists => TRUE);
-- SELECT add_retention_policy('scooter_telemetry', INTERVAL '90 days', if_not_exists => TRUE);
