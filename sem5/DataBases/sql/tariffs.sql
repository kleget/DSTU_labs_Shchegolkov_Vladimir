CREATE TABLE IF NOT EXISTS tariffs (
    -- Первичный ключ запрещает повтор названия. CHECK отсеивает пустые имена.
    name text PRIMARY KEY CHECK (btrim(name) <> ''),
    -- Цена хранится целым числом. PostgreSQL требует значение строго больше нуля.
    price_per_minute integer NOT NULL CHECK (price_per_minute > 0)
);
