CREATE TABLE IF NOT EXISTS tariffs (
    name text PRIMARY KEY CHECK (btrim(name) <> ''),
    price_per_minute integer NOT NULL CHECK (price_per_minute > 0)
);
