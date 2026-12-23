-- Схема для ЛР №6: хранение бинарных данных (BLOB / BYTEA) для самокатов.
-- По заданию п. 6.6.2 добавлено более двух бинарных полей: image_data, doc_data, extra_data.

CREATE TABLE IF NOT EXISTS scooters (
    id integer PRIMARY KEY,
    tags text[] NOT NULL,
    description text NOT NULL
);

INSERT INTO scooters (id, tags, description)
VALUES (1, ARRAY['GPS'], 'Городской самокат')
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS scooter_files (
    scooter_id integer PRIMARY KEY REFERENCES scooters(id) ON DELETE CASCADE,
    -- 1-е поле BYTEA: фотография самоката (изображение PNG/JPEG/GIF)
    image_name text,
    image_mime text,
    image_data bytea,
    -- 2-е поле BYTEA: технический документ самоката (PDF/DOCX/TXT)
    doc_name text,
    doc_mime text,
    doc_data bytea,
    -- 3-е поле BYTEA: дополнительный бинарный объект (QR-код / схема / аудио)
    extra_name text,
    extra_mime text,
    extra_data bytea,
    updated_at timestamp NOT NULL DEFAULT now()
);
