import hashlib
import mimetypes
import os
import struct
import tkinter as tk
import zlib
from contextlib import closing
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import psycopg2
from psycopg2 import extensions, sql

DEFAULT_LIMIT = 200
LIMIT_OPTIONS = ("100", "200", "500", "1000", "5000", "Все")
ALL_COLUMNS_LABEL = "Все столбцы"

ISOLATION_LEVELS = {
    "READ COMMITTED": extensions.ISOLATION_LEVEL_READ_COMMITTED,
    "REPEATABLE READ": extensions.ISOLATION_LEVEL_REPEATABLE_READ,
    "SERIALIZABLE": extensions.ISOLATION_LEVEL_SERIALIZABLE,
}

# Три бинарных поля BYTEA (по п. 6.6.2 задания — более двух полей для BLOB)
BLOB_SLOTS = {
    "image": ("image_name", "image_mime", "image_data"),
    "document": ("doc_name", "doc_mime", "doc_data"),
    "extra": ("extra_name", "extra_mime", "extra_data"),
}


def connect_db():
    """Открывает соединение с PostgreSQL (по умолчанию база scooter_labs)."""
    return psycopg2.connect(dbname=os.getenv("PGDATABASE", "scooter_labs"))


def run_in_tx(connection, tx_cursor, fn):
    """Выполняет fn(cursor) в авто-транзакции (ЛР №4) либо внутри открытой ручной транзакции (ЛР №5)."""
    if tx_cursor is None:
        with connection, connection.cursor() as cursor:
            return fn(cursor)

    tx_cursor.execute("SAVEPOINT _op_guard")
    try:
        result = fn(tx_cursor)
    except Exception:
        tx_cursor.execute("ROLLBACK TO SAVEPOINT _op_guard")
        tx_cursor.execute("RELEASE SAVEPOINT _op_guard")
        raise
    tx_cursor.execute("RELEASE SAVEPOINT _op_guard")
    return result


# =====================================================================
# БЛОК 1. Универсальная работа с таблицами, поиском, пагинацией и CRUD (ЛР №4)
# =====================================================================


def fetch_tables(connection, tx_cursor=None):
    """Возвращает список всех пользовательских таблиц схемы public."""

    def _query(cursor):
        cursor.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name
            """
        )
        return [row[0] for row in cursor.fetchall()]

    return run_in_tx(connection, tx_cursor, _query)


def fetch_table_meta(connection, table_name, tx_cursor=None):
    """Читает метаданные столбцов и первичный ключ выбранной таблицы."""

    def _query(cursor):
        cursor.execute(
            """
            SELECT column_name, data_type, udt_name, is_nullable, column_default
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s
            ORDER BY ordinal_position
            """,
            (table_name,),
        )
        columns = [
            {
                "name": name,
                "data_type": data_type,
                "udt_name": udt_name,
                "nullable": is_nullable == "YES",
                "default": column_default,
            }
            for name, data_type, udt_name, is_nullable, column_default in cursor.fetchall()
        ]
        cursor.execute(
            """
            SELECT a.attname
            FROM pg_index i
            JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
            WHERE i.indrelid = %s::regclass AND i.indisprimary
            ORDER BY array_position(i.indkey, a.attnum)
            """,
            (f"public.{table_name}",),
        )
        pk_columns = [row[0] for row in cursor.fetchall()]
        return columns, pk_columns

    return run_in_tx(connection, tx_cursor, _query)


def build_search_clause(columns, search_text, search_column=None):
    """Строит безопасный WHERE ILIKE; для BYTEA-полей ищет по размеру в байтах."""
    text = search_text.strip()
    if not text:
        return sql.SQL(""), []
    pattern = f"%{text}%"
    col_by_name = {col["name"]: col for col in columns}

    if search_column in col_by_name:
        targets = [col_by_name[search_column]]
    else:
        non_blob = [col for col in columns if col["udt_name"] != "bytea"]
        targets = non_blob or columns

    predicates = []
    for col in targets:
        col_id = sql.Identifier(col["name"])
        if col["udt_name"] == "bytea":
            predicates.append(sql.SQL("COALESCE(octet_length({})::text, '') ILIKE %s").format(col_id))
        else:
            predicates.append(sql.SQL("COALESCE({}::text, '') ILIKE %s").format(col_id))
    return sql.SQL(" WHERE ") + sql.SQL(" OR ").join(predicates), [pattern] * len(predicates)


def fetch_rows(
    connection,
    table_name,
    columns,
    pk_columns,
    search_text="",
    search_column=None,
    limit=DEFAULT_LIMIT,
    offset=0,
    tx_cursor=None,
):
    """Читает строки выбранной таблицы с поиском и пагинацией."""
    col_identifiers = sql.SQL(", ").join(sql.Identifier(col["name"]) for col in columns)
    order_cols = pk_columns or ([columns[0]["name"]] if columns else [])
    order_sql = (
        sql.SQL(" ORDER BY ") + sql.SQL(", ").join(sql.Identifier(c) for c in order_cols)
        if order_cols
        else sql.SQL("")
    )
    where_sql, params = build_search_clause(columns, search_text, search_column)
    table_id = sql.Identifier(table_name)

    data_query = sql.SQL("SELECT {} FROM {}").format(col_identifiers, table_id) + where_sql + order_sql
    data_params = list(params)
    if limit is not None:
        data_query += sql.SQL(" LIMIT %s OFFSET %s")
        data_params.extend([limit, max(0, offset)])
    count_query = sql.SQL("SELECT count(*) FROM {}").format(table_id) + where_sql

    def _query(cursor):
        cursor.execute(count_query, params)
        total_count = cursor.fetchone()[0]
        cursor.execute(data_query, data_params)
        return cursor.fetchall(), total_count

    return run_in_tx(connection, tx_cursor, _query)


def parse_limit_value(raw_text):
    """Разбирает лимит строк: целое > 0 или None для режима 'Все'."""
    text = raw_text.strip()
    if text.lower() in ("все", "all", "без лимита"):
        return None
    limit = int(text)
    if limit <= 0:
        raise ValueError
    return limit


def parse_entry_value(raw_text, col_meta):
    """Преобразует строку из поля формы в тип Python для PostgreSQL (включая BYTEA по пути к файлу)."""
    text = raw_text.strip()
    udt = col_meta["udt_name"]

    if udt == "bytea":
        if text == "":
            if col_meta["nullable"]:
                return None
            raise ValueError(f"Поле BYTEA «{col_meta['name']}» требует путь к файлу.")
        file_path = Path(text).expanduser()
        if not file_path.is_file():
            raise ValueError(
                f"Для поля BYTEA «{col_meta['name']}» укажите существующий путь к файлу, "
                "оставьте пустым (NULL) или используйте вкладку BLOB (ЛР №6)."
            )
        return psycopg2.Binary(file_path.read_bytes())

    if text == "":
        if col_meta["nullable"]:
            return None
        if col_meta["data_type"] == "ARRAY":
            return []
        if udt in ("int2", "int4", "int8", "numeric", "float4", "float8", "bool", "timestamp", "timestamptz", "date"):
            raise ValueError(f"Поле «{col_meta['name']}» не может быть пустым.")
        return ""

    if col_meta["data_type"] == "ARRAY":
        cleaned = text[1:-1] if text.startswith("{") and text.endswith("}") else text
        items = [part.strip() for part in cleaned.split(",") if part.strip()]
        if udt in ("_int2", "_int4", "_int8"):
            return [int(item) for item in items]
        return items

    if udt in ("int2", "int4", "int8"):
        return int(text)
    if udt in ("numeric", "float4", "float8"):
        return float(text)
    if udt == "bool":
        lowered = text.lower()
        if lowered in ("true", "t", "1", "да", "yes"):
            return True
        if lowered in ("false", "f", "0", "нет", "no"):
            return False
        raise ValueError(f"Поле «{col_meta['name']}» ожидает true/false.")
    return text


def format_for_table(value):
    """Форматирует значение ячейки для таблицы Treeview (включая размер BYTEA)."""
    if value is None:
        return "NULL"
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<BYTEA: {len(value)} байт>"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def format_for_entry(value):
    """Форматирует значение ячейки для подстановки в поле формы."""
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<BYTEA: {len(value)} байт>"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def format_db_error(error):
    """Возвращает понятное описание типовых ошибок ограничений PostgreSQL."""
    detail = str(error).strip()
    if isinstance(error, psycopg2.errors.UniqueViolation):
        return f"Запись с таким уникальным значением уже существует.\n\n{detail}"
    if isinstance(error, psycopg2.errors.ForeignKeyViolation):
        return f"Операция нарушает связь с другой таблицей (FOREIGN KEY).\n\n{detail}"
    if isinstance(error, psycopg2.errors.CheckViolation):
        return f"Значение не прошло проверку CHECK в таблице.\n\n{detail}"
    if isinstance(error, psycopg2.errors.NotNullViolation):
        return f"Обязательное поле (NOT NULL) не заполнено.\n\n{detail}"
    return detail


def insert_row(connection, table_name, columns, raw_inputs, tx_cursor=None):
    """Добавляет строку в выбранную таблицу."""
    insert_cols = []
    values = []
    for col in columns:
        raw_text = raw_inputs[col["name"]].strip()
        if raw_text == "" and col["default"] is not None:
            continue
        if col["udt_name"] == "bytea" and raw_text.startswith("<BYTEA:"):
            raw_text = ""
        insert_cols.append(col["name"])
        values.append(parse_entry_value(raw_text, col))

    if not insert_cols:
        query = sql.SQL("INSERT INTO {} DEFAULT VALUES").format(sql.Identifier(table_name))
    else:
        col_sql = sql.SQL(", ").join(sql.Identifier(name) for name in insert_cols)
        placeholders = sql.SQL(", ").join(sql.Placeholder() for _ in insert_cols)
        query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(table_name), col_sql, placeholders
        )
    run_in_tx(connection, tx_cursor, lambda cursor: cursor.execute(query, values))


def update_row(connection, table_name, columns, pk_columns, old_pk_values, raw_inputs, tx_cursor=None):
    """Обновляет строку по первичному ключу; неизменённые метки <BYTEA: ...> сохраняют прежние байты."""
    set_clauses = []
    values = []
    for col in columns:
        raw_text = raw_inputs[col["name"]].strip()
        if col["udt_name"] == "bytea" and raw_text.startswith("<BYTEA:"):
            continue
        set_clauses.append(sql.SQL("{} = %s").format(sql.Identifier(col["name"])))
        values.append(parse_entry_value(raw_text, col))

    if not set_clauses:
        return

    where_clauses = sql.SQL(" AND ").join(
        sql.SQL("{} = %s").format(sql.Identifier(pk)) for pk in pk_columns
    )
    query = sql.SQL("UPDATE {} SET {} WHERE {}").format(
        sql.Identifier(table_name),
        sql.SQL(", ").join(set_clauses),
        where_clauses,
    )
    run_in_tx(connection, tx_cursor, lambda cursor: cursor.execute(query, [*values, *old_pk_values]))


def delete_row(connection, table_name, pk_columns, pk_values, tx_cursor=None):
    """Удаляет выбранную строку по первичному ключу."""
    where_clauses = sql.SQL(" AND ").join(
        sql.SQL("{} = %s").format(sql.Identifier(pk)) for pk in pk_columns
    )
    query = sql.SQL("DELETE FROM {} WHERE {}").format(sql.Identifier(table_name), where_clauses)
    run_in_tx(connection, tx_cursor, lambda cursor: cursor.execute(query, pk_values))


# =====================================================================
# БЛОК 2. Управление транзакциями, уровнями изоляции и SAVEPOINT (ЛР №5)
# =====================================================================


def demo_read_committed(connection):
    """Метод 1 (READ COMMITTED): ручные COMMIT и ROLLBACK через try/except/finally."""
    connection.rollback()
    connection.set_isolation_level(extensions.ISOLATION_LEVEL_READ_COMMITTED)
    logs = []
    cursor = connection.cursor()
    try:
        cursor.execute("SHOW transaction_isolation")
        logs.append(f"Уровень изоляции: {cursor.fetchone()[0]}")

        cursor.execute("DELETE FROM tariffs WHERE name = %s", ("ЛР5_Ночной",))
        cursor.execute(
            "INSERT INTO tariffs (name, price_per_minute) VALUES (%s, %s)",
            ("ЛР5_Ночной", 6),
        )
        connection.commit()
        logs.append("COMMIT: тариф 'ЛР5_Ночной' (6 ₽/мин) сохранён.")

        cursor.execute(
            "UPDATE tariffs SET price_per_minute = %s WHERE name = %s",
            (15, "ЛР5_Ночной"),
        )
        cursor.execute("SELECT price_per_minute FROM tariffs WHERE name = %s", ("ЛР5_Ночной",))
        logs.append(f"Внутри транзакции (до ошибки) цена: {cursor.fetchone()[0]}")

        cursor.execute(
            "UPDATE tariffs SET price_per_minute = %s WHERE name = %s",
            (-5, "ЛР5_Ночной"),
        )
        connection.commit()
    except psycopg2.Error as error:
        logs.append(f"Ошибка PostgreSQL: {str(error).splitlines()[0]}")
        connection.rollback()
        logs.append("ROLLBACK: изменение цены на 15 отменено.")
    finally:
        cursor.close()

    with connection, connection.cursor() as check_cursor:
        check_cursor.execute("SELECT price_per_minute FROM tariffs WHERE name = %s", ("ЛР5_Ночной",))
        logs.append(f"Цена в БД после ROLLBACK: {check_cursor.fetchone()[0]}")
    return logs


def demo_repeatable_read(connection):
    """Метод 2 (REPEATABLE READ): оператор with и защита снимка данных от чужого COMMIT."""
    connection.rollback()
    with connection, connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO tariffs (name, price_per_minute) VALUES (%s, %s) "
            "ON CONFLICT (name) DO UPDATE SET price_per_minute = EXCLUDED.price_per_minute",
            ("ЛР5_Снимок", 7),
        )

    logs = []
    connection.set_isolation_level(extensions.ISOLATION_LEVEL_REPEATABLE_READ)
    try:
        with connection, connection.cursor() as cursor:
            cursor.execute("SHOW transaction_isolation")
            logs.append(f"Уровень изоляции: {cursor.fetchone()[0]}")

            cursor.execute("SELECT price_per_minute FROM tariffs WHERE name = %s", ("ЛР5_Снимок",))
            logs.append(f"1-е чтение 'ЛР5_Снимок' в транзакции: {cursor.fetchone()[0]}")

            with closing(connect_db()) as other_conn:
                with other_conn, other_conn.cursor() as other_cursor:
                    other_cursor.execute(
                        "UPDATE tariffs SET price_per_minute = %s WHERE name = %s",
                        (12, "ЛР5_Снимок"),
                    )
            logs.append("Соседнее соединение обновило цену на 12 и сделало COMMIT.")

            cursor.execute("SELECT price_per_minute FROM tariffs WHERE name = %s", ("ЛР5_Снимок",))
            logs.append(f"2-е чтение в той же транзакции (снимок): {cursor.fetchone()[0]}")
    finally:
        connection.set_isolation_level(extensions.ISOLATION_LEVEL_READ_COMMITTED)

    with connection, connection.cursor() as cursor:
        cursor.execute("SELECT price_per_minute FROM tariffs WHERE name = %s", ("ЛР5_Снимок",))
        logs.append(f"Чтение в новой транзакции после COMMIT: {cursor.fetchone()[0]}")
    return logs


def demo_serializable_savepoints(connection):
    """Метод 3 (SERIALIZABLE): SAVEPOINT, ROLLBACK TO SAVEPOINT и COMMIT."""
    connection.rollback()
    connection.set_isolation_level(extensions.ISOLATION_LEVEL_SERIALIZABLE)
    logs = []
    cursor = connection.cursor()
    try:
        cursor.execute("SHOW transaction_isolation")
        logs.append(f"Уровень изоляции: {cursor.fetchone()[0]}")

        cursor.execute("DELETE FROM tariffs WHERE name IN (%s, %s, %s)", ("ЛР5_Шаг1", "ЛР5_Шаг2", "ЛР5_Шаг3"))
        cursor.execute("SAVEPOINT sp_0")

        cursor.execute("INSERT INTO tariffs (name, price_per_minute) VALUES (%s, %s)", ("ЛР5_Шаг1", 6))
        cursor.execute("SAVEPOINT sp_1")
        logs.append("Добавлен 'ЛР5_Шаг1' → поставлена точка sp_1.")

        cursor.execute("INSERT INTO tariffs (name, price_per_minute) VALUES (%s, %s)", ("ЛР5_Шаг2", 8))
        cursor.execute("SAVEPOINT sp_2")
        cursor.execute("INSERT INTO tariffs (name, price_per_minute) VALUES (%s, %s)", ("ЛР5_Шаг3", 10))
        logs.append("Добавлены 'ЛР5_Шаг2' (sp_2) и 'ЛР5_Шаг3'.")

        cursor.execute("ROLLBACK TO SAVEPOINT sp_1")
        logs.append("ROLLBACK TO SAVEPOINT sp_1 → шаги 2 и 3 отменены, шаг 1 остался.")
        connection.commit()
        logs.append("COMMIT: в БД зафиксирован только 'ЛР5_Шаг1'.")
    except psycopg2.Error as error:
        connection.rollback()
        logs.append(f"Ошибка, выполнен ROLLBACK: {error}")
    finally:
        cursor.close()
        connection.set_isolation_level(extensions.ISOLATION_LEVEL_READ_COMMITTED)
    return logs


# =====================================================================
# БЛОК 3. Работа с BLOB / BYTEA через psycopg2.Binary() (ЛР №6)
# =====================================================================


def guess_mime_type(filename):
    """Определяет MIME-тип файла по расширению."""
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def _save_blob_slot(connection, slot_key, scooter_id, filename, raw_bytes, tx_cursor=None):
    """Универсальная запись потока байтов в выбранное поле BYTEA через psycopg2.Binary()."""
    name_col, mime_col, data_col = BLOB_SLOTS[slot_key]
    mime_type = guess_mime_type(filename)
    binary_wrapper = psycopg2.Binary(raw_bytes)

    query = sql.SQL(
        """
        INSERT INTO scooter_files (scooter_id, {name_col}, {mime_col}, {data_col}, updated_at)
        VALUES (%s, %s, %s, %s, now())
        ON CONFLICT (scooter_id) DO UPDATE
        SET {name_col} = EXCLUDED.{name_col},
            {mime_col} = EXCLUDED.{mime_col},
            {data_col} = EXCLUDED.{data_col},
            updated_at = now()
        """
    ).format(
        name_col=sql.Identifier(name_col),
        mime_col=sql.Identifier(mime_col),
        data_col=sql.Identifier(data_col),
    )
    run_in_tx(
        connection,
        tx_cursor,
        lambda cursor: cursor.execute(query, (scooter_id, filename, mime_type, binary_wrapper)),
    )
    return {
        "scooter_id": scooter_id,
        "filename": filename,
        "mime_type": mime_type,
        "size": len(raw_bytes),
        "sha256": hashlib.sha256(raw_bytes).hexdigest()[:16],
    }


def _read_blob_slot(connection, slot_key, scooter_id, output_path=None, tx_cursor=None):
    """Извлекает поле BYTEA через INNER JOIN со справочником scooters и при необходимости сохраняет на диск."""
    name_col, mime_col, data_col = BLOB_SLOTS[slot_key]
    query = sql.SQL(
        """
        SELECT s.id, s.description, f.{name_col}, f.{mime_col}, f.{data_col}
        FROM scooter_files f
        INNER JOIN scooters s ON s.id = f.scooter_id
        WHERE f.scooter_id = %s
        """
    ).format(
        name_col=sql.Identifier(name_col),
        mime_col=sql.Identifier(mime_col),
        data_col=sql.Identifier(data_col),
    )

    row = run_in_tx(connection, tx_cursor, lambda cursor: (cursor.execute(query, (scooter_id,)), cursor.fetchone())[1])
    if row is None or row[4] is None:
        return None

    sc_id, sc_desc, filename, mime_type, blob_view = row
    raw_bytes = bytes(blob_view)

    saved_to = None
    if output_path is not None:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as out_file:
            out_file.write(raw_bytes)
        saved_to = str(target)

    return {
        "scooter_id": sc_id,
        "scooter_desc": sc_desc,
        "filename": filename or f"scooter_{sc_id}_{slot_key}.bin",
        "mime_type": mime_type or "application/octet-stream",
        "data": raw_bytes,
        "size": len(raw_bytes),
        "sha256": hashlib.sha256(raw_bytes).hexdigest()[:16],
        "saved_to": saved_to,
    }


def save_image_blob(connection, scooter_id, file_path, tx_cursor=None):
    """Сохраняет изображение самоката (PNG/JPEG/GIF) в поле image_data BYTEA."""
    path = Path(file_path)
    return _save_blob_slot(connection, "image", scooter_id, path.name, path.read_bytes(), tx_cursor=tx_cursor)


def restore_image_blob(connection, scooter_id, output_path=None, tx_cursor=None):
    """Пункт 3 задания: читает и восстанавливает изображение самоката из поля image_data BYTEA."""
    return _read_blob_slot(connection, "image", scooter_id, output_path=output_path, tx_cursor=tx_cursor)


def save_document_blob(connection, scooter_id, file_path, tx_cursor=None):
    """Сохраняет документ самоката (PDF/DOCX/TXT) в поле doc_data BYTEA."""
    path = Path(file_path)
    return _save_blob_slot(connection, "document", scooter_id, path.name, path.read_bytes(), tx_cursor=tx_cursor)


def restore_document_blob(connection, scooter_id, output_path=None, tx_cursor=None):
    """Пункт 2 задания: читает и восстанавливает документ самоката из поля doc_data BYTEA."""
    return _read_blob_slot(connection, "document", scooter_id, output_path=output_path, tx_cursor=tx_cursor)


def save_extra_blob(connection, scooter_id, file_path, tx_cursor=None):
    """Сохраняет 3-й бинарный объект (QR-код / схема / аудио) в поле extra_data BYTEA."""
    path = Path(file_path)
    return _save_blob_slot(connection, "extra", scooter_id, path.name, path.read_bytes(), tx_cursor=tx_cursor)


def restore_extra_blob(connection, scooter_id, output_path=None, tx_cursor=None):
    """Читает и восстанавливает 3-й бинарный объект из поля extra_data BYTEA."""
    return _read_blob_slot(connection, "extra", scooter_id, output_path=output_path, tx_cursor=tx_cursor)


def fetch_scooter_files_summary(connection, tx_cursor=None):
    """Возвращает сводку по всем BLOB-записям (размеры через octet_length без загрузки тяжёлых байтов)."""
    query = """
        SELECT
            f.scooter_id,
            s.description,
            COALESCE(f.image_name, '—'),
            COALESCE(octet_length(f.image_data), 0),
            COALESCE(f.doc_name, '—'),
            COALESCE(octet_length(f.doc_data), 0),
            COALESCE(f.extra_name, '—'),
            COALESCE(octet_length(f.extra_data), 0),
            to_char(f.updated_at, 'YYYY-MM-DD HH24:MI:SS')
        FROM scooter_files f
        INNER JOIN scooters s ON s.id = f.scooter_id
        ORDER BY f.scooter_id ASC
    """
    return run_in_tx(connection, tx_cursor, lambda cursor: (cursor.execute(query), cursor.fetchall())[1])


def delete_scooter_blobs(connection, scooter_id, tx_cursor=None):
    """Удаляет BLOB-запись самоката из scooter_files."""
    run_in_tx(
        connection,
        tx_cursor,
        lambda cursor: cursor.execute("DELETE FROM scooter_files WHERE scooter_id = %s", (scooter_id,)),
    )


# --- Генерация тестовых бинарных файлов (PNG + PDF + QR-PNG) без внешних библиотек ---


def _pack_png_chunk(chunk_type, payload):
    crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + chunk_type + payload + struct.pack(">I", crc)


def build_scooter_card_png(scooter_id, width=180, height=110):
    """Генерирует валидный бинарный PNG с карточкой и силуэтом самоката."""
    rows = []
    hue_shift = (scooter_id * 37) % 80
    for y in range(height):
        row = bytearray([0])  # фильтр PNG None
        for x in range(width):
            # Фон-градиент карточки
            r, g, b = 28 + hue_shift // 2, 52 + y // 3, 96 + (x // 4)
            # Дорожка внизу
            if y > 88:
                r, g, b = 45, 50, 60
            # Колёса самоката
            dx1, dy1 = x - 52, y - 76
            dx2, dy2 = x - 128, y - 76
            if 100 <= dx1 * dx1 + dy1 * dy1 <= 225 or 100 <= dx2 * dx2 + dy2 * dy2 <= 225:
                r, g, b = 245, 200, 66
            # Дека и рулевая стойка самоката
            elif 52 <= x <= 124 and 72 <= y <= 77:
                r, g, b = 80, 220, 190
            elif 116 <= x <= 121 and 30 <= y <= 75:
                r, g, b = 80, 220, 190
            elif 104 <= x <= 128 and 27 <= y <= 32:
                r, g, b = 245, 200, 66
            row.extend((r, g, b))
        rows.append(bytes(row))

    raw_scanlines = b"".join(rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _pack_png_chunk(b"IHDR", ihdr)
        + _pack_png_chunk(b"IDAT", zlib.compress(raw_scanlines, 9))
        + _pack_png_chunk(b"IEND", b"")
    )


def build_qr_badge_png(scooter_id, size=108):
    """Генерирует валидный бинарный PNG с матричным QR-кодом самоката для 3-го поля BYTEA."""
    digest = hashlib.sha256(f"scooter-qr-{scooter_id}".encode("utf-8")).digest()
    cells = 9
    cell_px = size // cells
    rows = []
    for y in range(size):
        cy = min(cells - 1, y // cell_px)
        row = bytearray([0])
        for x in range(size):
            cx = min(cells - 1, x // cell_px)
            border = cx in (0, cells - 1) or cy in (0, cells - 1)
            bit_idx = (cy * cells + cx) % (len(digest) * 8)
            bit_on = (digest[bit_idx // 8] >> (bit_idx % 8)) & 1
            dark = border or bool(bit_on)
            color = (24, 32, 44) if dark else (242, 246, 252)
            row.extend(color)
        rows.append(bytes(row))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _pack_png_chunk(b"IHDR", ihdr)
        + _pack_png_chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
        + _pack_png_chunk(b"IEND", b"")
    )


def build_passport_pdf(scooter_id):
    """Генерирует валидный одностраничный PDF-документ техпаспорта самоката."""
    lines = [
        f"SCOOTER TECHNICAL PASSPORT #{scooter_id}",
        "Database: scooter_labs | Storage: PostgreSQL BYTEA",
        "Inspection status: PASSED | GPS module: ACTIVE",
        "Max speed: 25 km/h | Battery capacity: 12800 mAh",
    ]
    text_ops = ["BT", "/F1 13 Tf", "45 170 Td"]
    for idx, line in enumerate(lines):
        if idx > 0:
            text_ops.append("0 -24 Td")
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        text_ops.append(f"({safe}) Tj")
    text_ops.append("ET")
    stream_bytes = "\n".join(text_ops).encode("ascii")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 460 220] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
        + stream_bytes
        + b"\nendstream\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


def seed_demo_blobs(connection, scooter_id=1, tx_cursor=None):
    """Записывает демонстрационные PNG, PDF и QR-PNG во все 3 поля BYTEA выбранного самоката."""
    png_bytes = build_scooter_card_png(scooter_id)
    pdf_bytes = build_passport_pdf(scooter_id)
    qr_bytes = build_qr_badge_png(scooter_id)

    info_img = _save_blob_slot(
        connection, "image", scooter_id, f"scooter_{scooter_id}_photo.png", png_bytes, tx_cursor=tx_cursor
    )
    info_doc = _save_blob_slot(
        connection, "document", scooter_id, f"scooter_{scooter_id}_passport.pdf", pdf_bytes, tx_cursor=tx_cursor
    )
    info_qr = _save_blob_slot(
        connection, "extra", scooter_id, f"scooter_{scooter_id}_qr.png", qr_bytes, tx_cursor=tx_cursor
    )
    return info_img, info_doc, info_qr


# =====================================================================
# БЛОК 4. Графический интерфейс Tkinter (ЛР №4 + ЛР №5 + ЛР №6)
# =====================================================================


def show_database_browser(root, connection):
    """Строит единое окно: сверху транзакции (ЛР №5), в центре вкладки таблиц (ЛР №4) и BLOB (ЛР №6)."""
    root.title("Аренда самокатов — ЛР №4 + №5 + №6 (CRUD, транзакции и хранилище BLOB)")
    root.geometry("1180x820")
    root.minsize(980, 680)
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)

    panel = ttk.Frame(root, padding=10)
    panel.grid(row=0, column=0, sticky="nsew")
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(1, weight=1)

    state = {
        "tables": [],
        "current_table": "",
        "columns": [],
        "pk_columns": [],
        "entries": {},
        "row_raw": {},
        "selected_pk": None,
        "limit": DEFAULT_LIMIT,
        "page": 1,
        "total_pages": 1,
        "tx_cursor": None,
        "savepoints": [],
        "sp_counter": 0,
        "preview_photo": None,
        "qr_photo": None,
    }

    # --- Строка 0: общая панель транзакций и SAVEPOINT (ЛР №5 — действует на обе вкладки) ---
    tx_frame = ttk.LabelFrame(panel, text="Транзакции, уровни изоляции и SAVEPOINT (ЛР №5 — действует и на CRUD, и на BLOB)", padding=8)
    tx_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
    tx_frame.columnconfigure(0, weight=1)

    tx_left = ttk.Frame(tx_frame)
    tx_left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

    manual_row = ttk.Frame(tx_left)
    manual_row.grid(row=0, column=0, sticky="w", pady=(0, 6))
    ttk.Label(manual_row, text="Изоляция:").grid(row=0, column=0, padx=(0, 4))
    iso_var = tk.StringVar(value="SERIALIZABLE")
    iso_combo = ttk.Combobox(
        manual_row, textvariable=iso_var, values=list(ISOLATION_LEVELS.keys()), state="readonly", width=18
    )
    iso_combo.grid(row=0, column=1, padx=(0, 8))

    tx_start_btn = ttk.Button(manual_row, text="Начать транзакцию")
    tx_commit_btn = ttk.Button(manual_row, text="COMMIT", state="disabled")
    tx_rollback_btn = ttk.Button(manual_row, text="ROLLBACK", state="disabled")
    tx_start_btn.grid(row=0, column=2, padx=(0, 4))
    tx_commit_btn.grid(row=0, column=3, padx=(0, 4))
    tx_rollback_btn.grid(row=0, column=4)

    demo_row = ttk.Frame(tx_left)
    demo_row.grid(row=1, column=0, sticky="w", pady=(0, 6))
    ttk.Label(demo_row, text="Демо ЛР №5:").grid(row=0, column=0, padx=(0, 6))
    demo1_btn = ttk.Button(demo_row, text="1. READ COMMITTED (COMMIT/ROLLBACK)")
    demo2_btn = ttk.Button(demo_row, text="2. REPEATABLE READ (снимок)")
    demo3_btn = ttk.Button(demo_row, text="3. SERIALIZABLE (SAVEPOINT)")
    cleanup_btn = ttk.Button(demo_row, text="Убрать ЛР5_*")
    demo1_btn.grid(row=0, column=1, padx=(0, 4))
    demo2_btn.grid(row=0, column=2, padx=(0, 4))
    demo3_btn.grid(row=0, column=3, padx=(0, 8))
    cleanup_btn.grid(row=0, column=4)

    tx_status_var = tk.StringVar(value="Режим: автофиксация (каждое действие сразу сохраняется в БД)")
    ttk.Label(tx_left, textvariable=tx_status_var).grid(row=2, column=0, sticky="w")

    sp_panel = ttk.Frame(tx_frame)
    sp_panel.grid(row=0, column=1, sticky="ns")
    ttk.Label(sp_panel, text="Точки сохранения (SAVEPOINT):").grid(row=0, column=0, columnspan=2, sticky="w")

    sp_list_wrap = ttk.Frame(sp_panel)
    sp_list_wrap.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 4))
    sp_listbox = tk.Listbox(sp_list_wrap, height=3, width=28, exportselection=False)
    sp_scroll = ttk.Scrollbar(sp_list_wrap, orient="vertical", command=sp_listbox.yview)
    sp_listbox.configure(yscrollcommand=sp_scroll.set)
    sp_listbox.grid(row=0, column=0, sticky="ew")
    sp_scroll.grid(row=0, column=1, sticky="ns")

    sp_add_btn = ttk.Button(sp_panel, text="+ SAVEPOINT", state="disabled")
    sp_rollback_btn = ttk.Button(sp_panel, text="Откат к точке", state="disabled")
    sp_add_btn.grid(row=2, column=0, sticky="ew", padx=(0, 4))
    sp_rollback_btn.grid(row=2, column=1, sticky="ew")

    # --- Строка 1: вкладки (Вкладка 1 — таблицы ЛР №4; Вкладка 2 — BLOB-менеджер ЛР №6) ---
    notebook = ttk.Notebook(panel)
    notebook.grid(row=1, column=0, sticky="nsew", pady=(0, 8))

    tab_tables = ttk.Frame(notebook, padding=8)
    tab_blobs = ttk.Frame(notebook, padding=8)
    notebook.add(tab_tables, text="1. Таблицы БД, поиск и CRUD (ЛР №4 + №5)")
    notebook.add(tab_blobs, text="2. Хранилище BLOB: изображения и документы (ЛР №6)")

    # ==================== ВКЛАДКА 1: ВСЕ ТАБЛИЦЫ (ЛР №4) ====================
    tab_tables.columnconfigure(0, weight=1)
    tab_tables.rowconfigure(1, weight=1)

    toolbar = ttk.Frame(tab_tables)
    toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
    toolbar.columnconfigure(3, weight=1)

    ttk.Label(toolbar, text="Таблица:").grid(row=0, column=0, padx=(0, 4))
    table_var = tk.StringVar()
    table_combo = ttk.Combobox(toolbar, textvariable=table_var, state="readonly", width=15)
    table_combo.grid(row=0, column=1, padx=(0, 10))

    ttk.Label(toolbar, text="Поиск:").grid(row=0, column=2, padx=(0, 4))
    search_var = tk.StringVar()
    search_entry = ttk.Entry(toolbar, textvariable=search_var, width=18)
    search_entry.grid(row=0, column=3, sticky="ew", padx=(0, 6))

    search_col_var = tk.StringVar(value=ALL_COLUMNS_LABEL)
    search_col_combo = ttk.Combobox(toolbar, textvariable=search_col_var, state="readonly", width=15)
    search_col_combo.grid(row=0, column=4, padx=(0, 6))

    search_btn = ttk.Button(toolbar, text="Найти")
    reset_btn = ttk.Button(toolbar, text="Сброс")
    refresh_btn = ttk.Button(toolbar, text="Обновить")
    search_btn.grid(row=0, column=5, padx=(0, 4))
    reset_btn.grid(row=0, column=6, padx=(0, 8))
    refresh_btn.grid(row=0, column=7)

    table_frame = ttk.Frame(tab_tables)
    table_frame.grid(row=1, column=0, sticky="nsew")
    table_frame.columnconfigure(0, weight=1)
    table_frame.rowconfigure(0, weight=1)

    tree = ttk.Treeview(table_frame, show="headings", selectmode="browse")
    y_scroll = ttk.Scrollbar(table_frame, orient="vertical", command=tree.yview)
    x_scroll = ttk.Scrollbar(table_frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    y_scroll.grid(row=0, column=1, sticky="ns")
    x_scroll.grid(row=1, column=0, sticky="ew")

    nav_frame = ttk.Frame(tab_tables)
    nav_frame.grid(row=2, column=0, sticky="ew", pady=(6, 6))
    nav_frame.columnconfigure(0, weight=1)

    status_var = tk.StringVar(value="Готово")
    ttk.Label(nav_frame, textvariable=status_var).grid(row=0, column=0, sticky="w")

    paging_frame = ttk.Frame(nav_frame)
    paging_frame.grid(row=0, column=1, sticky="e")

    ttk.Label(paging_frame, text="Лимит:").grid(row=0, column=0, padx=(8, 4))
    limit_var = tk.StringVar(value=str(DEFAULT_LIMIT))
    limit_combo = ttk.Combobox(paging_frame, textvariable=limit_var, values=LIMIT_OPTIONS, width=7)
    limit_combo.grid(row=0, column=1, padx=(0, 10))

    first_btn = ttk.Button(paging_frame, text="|<<", width=3)
    prev_btn = ttk.Button(paging_frame, text="<", width=2)
    ttk.Label(paging_frame, text="Стр.").grid(row=0, column=4, padx=(4, 2))
    page_var = tk.StringVar(value="1")
    page_entry = ttk.Entry(paging_frame, textvariable=page_var, width=5, justify="center")
    total_pages_var = tk.StringVar(value="/ 1")
    ttk.Label(paging_frame, textvariable=total_pages_var).grid(row=0, column=6, padx=(2, 4))
    next_btn = ttk.Button(paging_frame, text=">", width=2)
    last_btn = ttk.Button(paging_frame, text=">>|", width=3)

    first_btn.grid(row=0, column=2, padx=1)
    prev_btn.grid(row=0, column=3, padx=1)
    page_entry.grid(row=0, column=5)
    next_btn.grid(row=0, column=7, padx=1)
    last_btn.grid(row=0, column=8, padx=1)

    form_frame = ttk.LabelFrame(tab_tables, text="Запись (добавление или редактирование выбранной строки)", padding=8)
    form_frame.grid(row=3, column=0, sticky="ew")
    form_frame.columnconfigure(0, weight=1)
    fields_frame = ttk.Frame(form_frame)
    fields_frame.grid(row=0, column=0, sticky="ew")

    actions_frame = ttk.Frame(form_frame)
    actions_frame.grid(row=1, column=0, sticky="w", pady=(8, 0))
    add_btn = ttk.Button(actions_frame, text="Добавить")
    update_btn = ttk.Button(actions_frame, text="Сохранить изменения", state="disabled")
    delete_btn = ttk.Button(actions_frame, text="Удалить", state="disabled")
    clear_btn = ttk.Button(actions_frame, text="Очистить форму")
    add_btn.grid(row=0, column=0, padx=(0, 6))
    update_btn.grid(row=0, column=1, padx=(0, 6))
    delete_btn.grid(row=0, column=2, padx=(0, 6))
    clear_btn.grid(row=0, column=3)

    # ==================== ВКЛАДКА 2: МЕНЕДЖЕР BLOB (ЛР №6) ====================
    tab_blobs.columnconfigure(0, weight=3)
    tab_blobs.columnconfigure(1, weight=2)
    tab_blobs.rowconfigure(1, weight=1)

    blob_top = ttk.Frame(tab_blobs)
    blob_top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))

    ttk.Label(blob_top, text="ID самоката (из scooters):").grid(row=0, column=0, padx=(0, 6))
    blob_scooter_var = tk.StringVar(value="1")
    blob_scooter_entry = ttk.Entry(blob_top, textvariable=blob_scooter_var, width=8)
    blob_scooter_entry.grid(row=0, column=1, padx=(0, 8))

    blob_inspect_btn = ttk.Button(blob_top, text="Показать из БД")
    blob_seed_btn = ttk.Button(blob_top, text="Заполнить демо-файлами (PNG + PDF + QR)")
    blob_delete_btn = ttk.Button(blob_top, text="Удалить BLOB-запись")
    blob_refresh_btn = ttk.Button(blob_top, text="Обновить список")
    blob_inspect_btn.grid(row=0, column=2, padx=(0, 6))
    blob_seed_btn.grid(row=0, column=3, padx=(0, 6))
    blob_delete_btn.grid(row=0, column=4, padx=(0, 6))
    blob_refresh_btn.grid(row=0, column=5)

    # Левая часть вкладки 2: таблица записей scooter_files + кнопки загрузки/восстановления 3 полей BYTEA
    blob_left = ttk.Frame(tab_blobs)
    blob_left.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
    blob_left.columnconfigure(0, weight=1)
    blob_left.rowconfigure(0, weight=1)

    blob_tree_wrap = ttk.LabelFrame(blob_left, text="Записи в scooter_files (3 поля BYTEA, INNER JOIN scooters)", padding=6)
    blob_tree_wrap.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
    blob_tree_wrap.columnconfigure(0, weight=1)
    blob_tree_wrap.rowconfigure(0, weight=1)

    blob_cols = ("scooter_id", "desc", "img_name", "img_size", "doc_name", "doc_size", "ext_name", "ext_size", "updated")
    blob_tree = ttk.Treeview(blob_tree_wrap, columns=blob_cols, show="headings", selectmode="browse", height=8)
    blob_headings = {
        "scooter_id": ("ID", 55),
        "desc": ("Самокат", 150),
        "img_name": ("Фото", 130),
        "img_size": ("Байт", 65),
        "doc_name": ("Документ", 140),
        "doc_size": ("Байт", 65),
        "ext_name": ("Доп. BLOB", 125),
        "ext_size": ("Байт", 65),
        "updated": ("Обновлено", 135),
    }
    for cid, (title, width) in blob_headings.items():
        blob_tree.heading(cid, text=title)
        blob_tree.column(cid, width=width, minwidth=50, anchor="w")

    bt_y = ttk.Scrollbar(blob_tree_wrap, orient="vertical", command=blob_tree.yview)
    bt_x = ttk.Scrollbar(blob_tree_wrap, orient="horizontal", command=blob_tree.xview)
    blob_tree.configure(yscrollcommand=bt_y.set, xscrollcommand=bt_x.set)
    blob_tree.grid(row=0, column=0, sticky="nsew")
    bt_y.grid(row=0, column=1, sticky="ns")
    bt_x.grid(row=1, column=0, sticky="ew")

    slots_frame = ttk.LabelFrame(blob_left, text="Операции чтения и записи BLOB через psycopg2.Binary()", padding=8)
    slots_frame.grid(row=1, column=0, sticky="ew")
    slots_frame.columnconfigure(1, weight=1)
    slots_frame.columnconfigure(2, weight=1)

    ttk.Label(slots_frame, text="1. image_data (BYTEA — фото):").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
    img_upload_btn = ttk.Button(slots_frame, text="Загрузить изображение в БД...")
    img_restore_btn = ttk.Button(slots_frame, text="Восстановить изображение на диск...")
    img_upload_btn.grid(row=0, column=1, sticky="ew", padx=(0, 6), pady=3)
    img_restore_btn.grid(row=0, column=2, sticky="ew", pady=3)

    ttk.Label(slots_frame, text="2. doc_data (BYTEA — документ):").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=3)
    doc_upload_btn = ttk.Button(slots_frame, text="Загрузить документ в БД...")
    doc_restore_btn = ttk.Button(slots_frame, text="Восстановить документ на диск...")
    doc_upload_btn.grid(row=1, column=1, sticky="ew", padx=(0, 6), pady=3)
    doc_restore_btn.grid(row=1, column=2, sticky="ew", pady=3)

    ttk.Label(slots_frame, text="3. extra_data (BYTEA — QR / файл):").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=3)
    ext_upload_btn = ttk.Button(slots_frame, text="Загрузить доп. файл в БД...")
    ext_restore_btn = ttk.Button(slots_frame, text="Восстановить доп. файл на диск...")
    ext_upload_btn.grid(row=2, column=1, sticky="ew", padx=(0, 6), pady=3)
    ext_restore_btn.grid(row=2, column=2, sticky="ew", pady=3)

    # Правая часть вкладки 2: живой предпросмотр изображения, QR и метаданных документа из БД
    preview_frame = ttk.LabelFrame(tab_blobs, text="Предпросмотр бинарных данных из PostgreSQL", padding=8)
    preview_frame.grid(row=1, column=1, sticky="nsew")
    preview_frame.columnconfigure(0, weight=1)
    preview_frame.rowconfigure(2, weight=1)

    images_box = ttk.Frame(preview_frame)
    images_box.grid(row=0, column=0, sticky="ew", pady=(0, 6))
    images_box.columnconfigure(0, weight=1)
    images_box.columnconfigure(1, weight=1)

    photo_preview_lbl = ttk.Label(images_box, text="Фото (image_data)\nнет данных", anchor="center", justify="center")
    qr_preview_lbl = ttk.Label(images_box, text="Доп. BLOB (extra_data)\nнет данных", anchor="center", justify="center")
    photo_preview_lbl.grid(row=0, column=0, padx=(0, 6))
    qr_preview_lbl.grid(row=0, column=1)

    ttk.Label(preview_frame, text="Сведения о полях BYTEA и содержимое документа:").grid(
        row=1, column=0, sticky="w", pady=(2, 4)
    )
    doc_preview_text = tk.Text(preview_frame, wrap="word", height=10, width=38, state="disabled")
    doc_preview_text.grid(row=2, column=0, sticky="nsew")

    # --- Строка 2: общий журнал операций (внизу окна, виден на обеих вкладках) ---
    log_frame = ttk.LabelFrame(panel, text="Журнал транзакций и операций с BLOB", padding=6)
    log_frame.grid(row=2, column=0, sticky="ew")
    log_frame.columnconfigure(0, weight=1)

    log_text = tk.Text(log_frame, wrap="word", state="disabled", height=5)
    log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=log_text.yview)
    log_text.configure(yscrollcommand=log_scroll.set)
    log_text.grid(row=0, column=0, sticky="ew")
    log_scroll.grid(row=0, column=1, sticky="ns")
    ttk.Button(
        log_frame,
        text="Очистить журнал",
        command=lambda: (
            log_text.configure(state="normal"),
            log_text.delete("1.0", tk.END),
            log_text.configure(state="disabled"),
        ),
    ).grid(row=0, column=2, padx=(8, 0), sticky="ns")

    def append_log(*lines):
        log_text.configure(state="normal")
        for line in lines:
            log_text.insert(tk.END, line + "\n")
        log_text.see(tk.END)
        log_text.configure(state="disabled")

    def set_doc_preview(text):
        doc_preview_text.configure(state="normal")
        doc_preview_text.delete("1.0", tk.END)
        doc_preview_text.insert(tk.END, text)
        doc_preview_text.configure(state="disabled")

    # --- Обработчики вкладки 1 (таблицы ЛР №4) ---

    def clear_form():
        for entry in state["entries"].values():
            entry.delete(0, tk.END)
        for selected in tree.selection():
            tree.selection_remove(selected)
        state["selected_pk"] = None
        update_btn.configure(state="disabled")
        delete_btn.configure(state="disabled")

    def build_form_fields():
        for widget in fields_frame.winfo_children():
            widget.destroy()
        state["entries"] = {}

        pk_set = set(state["pk_columns"])
        for index, col in enumerate(state["columns"]):
            grid_row = (index // 3) * 2
            grid_col = index % 3
            fields_frame.columnconfigure(grid_col, weight=1)

            tags = []
            if col["name"] in pk_set:
                tags.append("PK")
            if col["udt_name"] == "bytea":
                tags.append("BYTEA: путь к файлу или пусто")
            else:
                tags.append("text[]" if col["data_type"] == "ARRAY" else col["udt_name"])
                if col["nullable"]:
                    tags.append("пусто=NULL")
            label_text = f"{col['name']} ({', '.join(tags)})"

            ttk.Label(fields_frame, text=label_text).grid(
                row=grid_row, column=grid_col, sticky="w", padx=(0, 10), pady=(2, 0)
            )
            entry = ttk.Entry(fields_frame)
            entry.grid(row=grid_row + 1, column=grid_col, sticky="ew", padx=(0, 10), pady=(0, 4))
            state["entries"][col["name"]] = entry

    def refresh_sp_listbox():
        sp_listbox.delete(0, tk.END)
        for sp in state["savepoints"]:
            sp_listbox.insert(tk.END, sp)
        if state["savepoints"]:
            sp_listbox.selection_set(tk.END)

    def sync_tx_controls():
        active = state["tx_cursor"] is not None
        outside_state = "disabled" if active else "normal"
        inside_state = "normal" if active else "disabled"

        iso_combo.configure(state="disabled" if active else "readonly")
        tx_start_btn.configure(state=outside_state)
        demo1_btn.configure(state=outside_state)
        demo2_btn.configure(state=outside_state)
        demo3_btn.configure(state=outside_state)
        cleanup_btn.configure(state=outside_state)

        tx_commit_btn.configure(state=inside_state)
        tx_rollback_btn.configure(state=inside_state)
        sp_add_btn.configure(state=inside_state)
        sp_rollback_btn.configure(state=inside_state)

        if active:
            tx_status_var.set(
                f"Режим: открыта транзакция ({iso_var.get()}) | точек SAVEPOINT: {len(state['savepoints'])}"
            )
        else:
            tx_status_var.set("Режим: автофиксация (каждое действие сразу сохраняется в БД)")

    def update_paging_controls():
        page_var.set(str(state["page"]))
        total_pages_var.set(f"/ {state['total_pages']}")
        has_prev = state["limit"] is not None and state["page"] > 1
        has_next = state["limit"] is not None and state["page"] < state["total_pages"]
        first_btn.configure(state="normal" if has_prev else "disabled")
        prev_btn.configure(state="normal" if has_prev else "disabled")
        next_btn.configure(state="normal" if has_next else "disabled")
        last_btn.configure(state="normal" if has_next else "disabled")
        page_entry.configure(state="normal" if state["total_pages"] > 1 else "disabled")

    def refresh(status_prefix=None):
        table_name = state["current_table"]
        if not table_name:
            return
        selected_col = search_col_var.get()
        search_col = None if selected_col == ALL_COLUMNS_LABEL else selected_col
        limit = state["limit"]
        offset = (state["page"] - 1) * limit if limit is not None else 0
        tx_cursor = state["tx_cursor"]

        if limit is None:
            root.configure(cursor="watch")
            root.update_idletasks()
        try:
            rows, total = fetch_rows(
                connection,
                table_name,
                state["columns"],
                state["pk_columns"],
                search_text=search_var.get(),
                search_column=search_col,
                limit=limit,
                offset=offset,
                tx_cursor=tx_cursor,
            )
            total_pages = max(1, (total + limit - 1) // limit) if limit is not None else 1
            if state["page"] > total_pages:
                state["page"] = total_pages
                offset = (state["page"] - 1) * limit
                rows, total = fetch_rows(
                    connection,
                    table_name,
                    state["columns"],
                    state["pk_columns"],
                    search_text=search_var.get(),
                    search_column=search_col,
                    limit=limit,
                    offset=offset,
                    tx_cursor=tx_cursor,
                )
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка чтения", format_db_error(error), parent=root)
            return
        finally:
            if limit is None:
                root.configure(cursor="")

        state["total_pages"] = total_pages
        tree.delete(*tree.get_children())
        state["row_raw"] = {}
        pk_indices = [
            idx for idx, col in enumerate(state["columns"]) if col["name"] in state["pk_columns"]
        ]

        for row in rows:
            item_id = tree.insert("", "end", values=[format_for_table(val) for val in row])
            state["row_raw"][item_id] = (row, tuple(row[idx] for idx in pk_indices))

        state["selected_pk"] = None
        update_btn.configure(state="disabled")
        delete_btn.configure(state="disabled")
        update_paging_controls()

        scope = "внутри транзакции" if tx_cursor is not None else "в БД"
        if total == 0:
            count_text = f"Таблица «{table_name}» ({scope}): записей нет (0)"
        elif limit is None:
            count_text = f"Таблица «{table_name}» ({scope}): показаны все {len(rows)} из {total}"
        else:
            count_text = f"Таблица «{table_name}» ({scope}): строки {offset + 1}–{offset + len(rows)} из {total}"
        status_var.set(f"{status_prefix} | {count_text}" if status_prefix else count_text)

    def refresh_all(status_prefix=None):
        refresh(status_prefix)
        refresh_blob_summary()

    def go_to_page(target_page):
        state["page"] = max(1, min(target_page, state["total_pages"]))
        refresh()

    def sync_limit_from_ui():
        try:
            new_limit = parse_limit_value(limit_var.get())
        except ValueError:
            messagebox.showerror(
                "Проверь лимит",
                "Укажите целое число больше 0 или выберите «Все».",
                parent=root,
            )
            limit_var.set("Все" if state["limit"] is None else str(state["limit"]))
            return False
        if new_limit != state["limit"]:
            state["limit"] = new_limit
            state["page"] = 1
            return True
        return None

    def on_limit_change(_event=None):
        if sync_limit_from_ui() is not False:
            refresh()

    def on_page_submit(_event=None):
        try:
            target = int(page_var.get().strip())
        except ValueError:
            page_var.set(str(state["page"]))
            return
        go_to_page(target)

    def on_refresh():
        changed = sync_limit_from_ui()
        if changed is False:
            return
        if changed is None:
            try:
                typed_page = int(page_var.get().strip())
                state["page"] = max(1, min(typed_page, state["total_pages"]))
            except ValueError:
                pass
        refresh_all()

    def load_table(table_name):
        try:
            columns, pk_columns = fetch_table_meta(connection, table_name, tx_cursor=state["tx_cursor"])
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка схемы", format_db_error(error), parent=root)
            return

        state["current_table"] = table_name
        state["columns"] = columns
        state["pk_columns"] = pk_columns

        col_names = [col["name"] for col in columns]
        search_col_combo.configure(values=[ALL_COLUMNS_LABEL, *col_names])
        search_col_var.set(ALL_COLUMNS_LABEL)

        tree.configure(columns=col_names)
        for col in columns:
            width = 155 if col["udt_name"] in ("text", "_text", "timestamp", "bytea") else 95
            tree.heading(col["name"], text=col["name"])
            tree.column(col["name"], width=width, minwidth=70, anchor="w")

        build_form_fields()
        clear_form()
        state["page"] = 1
        refresh()

    def on_table_change(_event=None):
        search_var.set("")
        load_table(table_var.get())

    def on_row_select(_event=None):
        selection = tree.selection()
        if not selection:
            return
        raw_row, pk_values = state["row_raw"][selection[0]]
        for col, value in zip(state["columns"], raw_row):
            entry = state["entries"][col["name"]]
            entry.delete(0, tk.END)
            entry.insert(0, format_for_entry(value))
        state["selected_pk"] = pk_values
        can_modify = "normal" if state["pk_columns"] else "disabled"
        update_btn.configure(state=can_modify)
        delete_btn.configure(state=can_modify)

    def collect_inputs():
        return {name: entry.get() for name, entry in state["entries"].items()}

    def on_add():
        try:
            insert_row(
                connection,
                state["current_table"],
                state["columns"],
                collect_inputs(),
                tx_cursor=state["tx_cursor"],
            )
        except ValueError as error:
            messagebox.showerror("Проверь ввод", str(error), parent=root)
            return
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка добавления", format_db_error(error), parent=root)
            if state["tx_cursor"] is not None:
                append_log(f"[Транзакция] Ошибка INSERT (спасено через SAVEPOINT): {str(error).splitlines()[0]}")
            return
        clear_form()
        if state["tx_cursor"] is not None:
            append_log(f"[Транзакция] INSERT в '{state['current_table']}' (ожидает COMMIT).")
        refresh_all("Запись добавлена")

    def on_update():
        if state["selected_pk"] is None or not state["pk_columns"]:
            messagebox.showwarning("Не выбрана строка", "Выберите строку в таблице для изменения.", parent=root)
            return
        try:
            update_row(
                connection,
                state["current_table"],
                state["columns"],
                state["pk_columns"],
                state["selected_pk"],
                collect_inputs(),
                tx_cursor=state["tx_cursor"],
            )
        except ValueError as error:
            messagebox.showerror("Проверь ввод", str(error), parent=root)
            return
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка обновления", format_db_error(error), parent=root)
            if state["tx_cursor"] is not None:
                append_log(f"[Транзакция] Ошибка UPDATE (спасено через SAVEPOINT): {str(error).splitlines()[0]}")
            return
        clear_form()
        if state["tx_cursor"] is not None:
            append_log(f"[Транзакция] UPDATE в '{state['current_table']}' (ожидает COMMIT).")
        refresh_all("Изменения сохранены")

    def on_delete():
        if state["selected_pk"] is None or not state["pk_columns"]:
            messagebox.showwarning("Не выбрана строка", "Выберите строку в таблице для удаления.", parent=root)
            return
        if not messagebox.askyesno("Удаление записи", "Удалить выбранную строку?", parent=root):
            return
        try:
            delete_row(
                connection,
                state["current_table"],
                state["pk_columns"],
                state["selected_pk"],
                tx_cursor=state["tx_cursor"],
            )
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка удаления", format_db_error(error), parent=root)
            if state["tx_cursor"] is not None:
                append_log(f"[Транзакция] Ошибка DELETE (спасено через SAVEPOINT): {str(error).splitlines()[0]}")
            return
        clear_form()
        if state["tx_cursor"] is not None:
            append_log(f"[Транзакция] DELETE в '{state['current_table']}' (ожидает COMMIT).")
        refresh_all("Запись удалена")

    # --- Обработчики вкладки 2 (менеджер BLOB ЛР №6) ---

    def parse_scooter_id():
        try:
            sc_id = int(blob_scooter_var.get().strip())
            if sc_id <= 0:
                raise ValueError
            return sc_id
        except ValueError:
            messagebox.showerror("Проверь ID", "Введите целый положительный ID самоката (например, 1).", parent=root)
            return None

    def render_image_widget(widget, holder_key, blob_info, title):
        if blob_info is None:
            state[holder_key] = None
            widget.configure(image="", text=f"{title}\n(пусто)")
            return
        try:
            photo = tk.PhotoImage(data=blob_info["data"])
            if photo.width() > 220 or photo.height() > 150:
                scale = max(1, max(photo.width() // 200, photo.height() // 140))
                photo = photo.subsample(scale, scale)
            state[holder_key] = photo
            widget.configure(image=photo, text="")
        except tk.TclError:
            state[holder_key] = None
            widget.configure(
                image="",
                text=f"{title}\n{blob_info['filename']}\n({blob_info['size']} байт)",
            )

    def inspect_scooter_blobs(scooter_id=None):
        if scooter_id is None:
            scooter_id = parse_scooter_id()
            if scooter_id is None:
                return
        tx_cursor = state["tx_cursor"]
        try:
            img_info = restore_image_blob(connection, scooter_id, tx_cursor=tx_cursor)
            doc_info = restore_document_blob(connection, scooter_id, tx_cursor=tx_cursor)
            ext_info = restore_extra_blob(connection, scooter_id, tx_cursor=tx_cursor)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка чтения BLOB", format_db_error(error), parent=root)
            return

        render_image_widget(photo_preview_lbl, "preview_photo", img_info, "Фото (image_data)")
        render_image_widget(qr_preview_lbl, "qr_photo", ext_info, "Доп. BLOB (extra_data)")

        if img_info is None and doc_info is None and ext_info is None:
            set_doc_preview(f"Для самоката #{scooter_id} пока нет загруженных BLOB-данных.")
            return

        desc = (img_info or doc_info or ext_info)["scooter_desc"]
        lines = [f"Самокат #{scooter_id}: {desc}", ""]
        for title, info in (
            ("1. Изображение (image_data)", img_info),
            ("2. Документ (doc_data)", doc_info),
            ("3. Доп. BLOB (extra_data)", ext_info),
        ):
            if info is None:
                lines.append(f"{title}: NULL")
            else:
                lines.append(
                    f"{title}: {info['filename']} | {info['mime_type']} | "
                    f"{info['size']} байт | sha256={info['sha256']}…"
                )

        if doc_info is not None:
            lines.append("\n--- Фрагмент документа ---")
            raw = doc_info["data"]
            printable = "".join(
                ch for ch in raw[:600].decode("utf-8", errors="replace") if ch.isprintable() or ch in "\n\t "
            )
            lines.append(printable.strip()[:380])
        set_doc_preview("\n".join(lines))

    def refresh_blob_summary():
        try:
            rows = fetch_scooter_files_summary(connection, tx_cursor=state["tx_cursor"])
        except psycopg2.Error:
            return
        blob_tree.delete(*blob_tree.get_children())
        for row in rows:
            blob_tree.insert("", "end", values=row)

    def on_blob_row_select(_event=None):
        selection = blob_tree.selection()
        if not selection:
            return
        sc_id = int(blob_tree.item(selection[0], "values")[0])
        blob_scooter_var.set(str(sc_id))
        inspect_scooter_blobs(sc_id)

    def on_seed_blobs():
        sc_id = parse_scooter_id()
        if sc_id is None:
            return
        try:
            info_img, info_doc, info_qr = seed_demo_blobs(connection, sc_id, tx_cursor=state["tx_cursor"])
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка записи BLOB", format_db_error(error), parent=root)
            return
        append_log(
            f"[BLOB] Самокат #{sc_id}: записаны 3 поля BYTEA через psycopg2.Binary() — "
            f"{info_img['filename']} ({info_img['size']} Б), "
            f"{info_doc['filename']} ({info_doc['size']} Б), "
            f"{info_qr['filename']} ({info_qr['size']} Б)."
        )
        refresh_all("Демо-файлы BLOB записаны")
        inspect_scooter_blobs(sc_id)

    def upload_slot_dialog(slot_key, label_ru, filetypes):
        sc_id = parse_scooter_id()
        if sc_id is None:
            return
        chosen = filedialog.askopenfilename(title=f"Выберите файл ({label_ru})", filetypes=filetypes, parent=root)
        if not chosen:
            return
        save_fn = {
            "image": save_image_blob,
            "document": save_document_blob,
            "extra": save_extra_blob,
        }[slot_key]
        try:
            info = save_fn(connection, sc_id, chosen, tx_cursor=state["tx_cursor"])
        except (OSError, psycopg2.Error) as error:
            msg = format_db_error(error) if isinstance(error, psycopg2.Error) else str(error)
            messagebox.showerror("Ошибка загрузки BLOB", msg, parent=root)
            return
        append_log(
            f"[BLOB INSERT/UPDATE] Самокат #{sc_id} ({label_ru}): '{info['filename']}' "
            f"({info['size']} байт, {info['mime_type']}, sha256={info['sha256']}…)."
        )
        refresh_all(f"Загружен {info['filename']}")
        inspect_scooter_blobs(sc_id)

    def restore_slot_dialog(slot_key, label_ru):
        sc_id = parse_scooter_id()
        if sc_id is None:
            return
        restore_fn = {
            "image": restore_image_blob,
            "document": restore_document_blob,
            "extra": restore_extra_blob,
        }[slot_key]
        try:
            info = restore_fn(connection, sc_id, tx_cursor=state["tx_cursor"])
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка чтения BLOB", format_db_error(error), parent=root)
            return
        if info is None:
            messagebox.showwarning(
                "Нет данных",
                f"У самоката #{sc_id} поле «{label_ru}» пустое (NULL).",
                parent=root,
            )
            return

        target = filedialog.asksaveasfilename(
            title=f"Сохранить {label_ru} из БД",
            initialfile=info["filename"],
            parent=root,
        )
        if not target:
            return
        try:
            restored = restore_fn(connection, sc_id, output_path=target, tx_cursor=state["tx_cursor"])
        except (OSError, psycopg2.Error) as error:
            messagebox.showerror("Ошибка сохранения файла", str(error), parent=root)
            return
        append_log(
            f"[BLOB RESTORE] Самокат #{sc_id} ({label_ru}) восстановлен в '{restored['saved_to']}' "
            f"({restored['size']} байт, sha256={restored['sha256']}…)."
        )
        messagebox.showinfo(
            "Файл восстановлен",
            f"Файл успешно восстановлен из PostgreSQL:\n{restored['saved_to']}\nРазмер: {restored['size']} байт",
            parent=root,
        )

    def on_delete_blobs():
        sc_id = parse_scooter_id()
        if sc_id is None:
            return
        if not messagebox.askyesno("Удаление BLOB", f"Удалить все BLOB-файлы самоката #{sc_id}?", parent=root):
            return
        try:
            delete_scooter_blobs(connection, sc_id, tx_cursor=state["tx_cursor"])
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка удаления", format_db_error(error), parent=root)
            return
        append_log(f"[BLOB DELETE] Удалена запись scooter_files для самоката #{sc_id}.")
        refresh_all("BLOB-запись удалена")
        inspect_scooter_blobs(sc_id)

    # --- Обработчики транзакций (ЛР №5) ---

    def on_tx_start():
        connection.rollback()
        level_const = ISOLATION_LEVELS[iso_var.get()]
        connection.set_isolation_level(level_const)
        cursor = connection.cursor()
        try:
            cursor.execute("SHOW transaction_isolation")
            actual_level = cursor.fetchone()[0]
            cursor.execute("SAVEPOINT sp_0")
        except psycopg2.Error as error:
            connection.rollback()
            cursor.close()
            connection.set_isolation_level(extensions.ISOLATION_LEVEL_READ_COMMITTED)
            messagebox.showerror("Ошибка транзакции", format_db_error(error), parent=root)
            return

        state["tx_cursor"] = cursor
        state["savepoints"] = ["sp_0"]
        state["sp_counter"] = 0
        refresh_sp_listbox()
        sync_tx_controls()
        append_log(f"[Транзакция открыта] Уровень: {actual_level} | Создана начальная точка sp_0.")
        refresh_all()

    def on_sp_add():
        cursor = state["tx_cursor"]
        if cursor is None:
            return
        state["sp_counter"] += 1
        sp_name = f"sp_{state['sp_counter']}"
        try:
            cursor.execute(f"SAVEPOINT {sp_name}")
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка SAVEPOINT", format_db_error(error), parent=root)
            return
        state["savepoints"].append(sp_name)
        refresh_sp_listbox()
        sync_tx_controls()
        append_log(f"[SAVEPOINT] Создана точка сохранения {sp_name}.")

    def on_sp_rollback():
        cursor = state["tx_cursor"]
        if cursor is None:
            return
        selection = sp_listbox.curselection()
        if not selection:
            messagebox.showwarning("Выбор точки", "Выберите точку сохранения в списке.", parent=root)
            return
        idx = selection[0]
        target = state["savepoints"][idx]
        try:
            cursor.execute(f"ROLLBACK TO SAVEPOINT {target}")
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка отката", format_db_error(error), parent=root)
            return
        state["savepoints"] = state["savepoints"][: idx + 1]
        refresh_sp_listbox()
        sync_tx_controls()
        append_log(f"[ROLLBACK TO SAVEPOINT] Откат к {target} (последующие точки удалены).")
        refresh_all("Откат к " + target)

    def finish_tx(commit):
        cursor = state["tx_cursor"]
        if cursor is None:
            return
        try:
            if commit:
                connection.commit()
                append_log("[COMMIT] Все изменения (включая BLOB) сохранены в БД.", "")
                prefix = "Транзакция зафиксирована"
            else:
                connection.rollback()
                append_log("[ROLLBACK] Все изменения (включая BLOB) отменены.", "")
                prefix = "Транзакция отменена"
        except psycopg2.Error as error:
            connection.rollback()
            messagebox.showerror("Ошибка завершения", format_db_error(error), parent=root)
            prefix = "Откат после ошибки"
        finally:
            cursor.close()
            state["tx_cursor"] = None
            state["savepoints"] = []
            state["sp_counter"] = 0
            connection.set_isolation_level(extensions.ISOLATION_LEVEL_READ_COMMITTED)
            refresh_sp_listbox()
            sync_tx_controls()
            refresh_all(prefix)

    def run_demo(title, fn):
        try:
            logs = fn(connection)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка демонстрации", format_db_error(error), parent=root)
            return
        append_log(f"=== {title} ===", *logs, "")
        if "tariffs" in state["tables"] and state["current_table"] != "tariffs":
            table_var.set("tariffs")
            search_var.set("")
            load_table("tariffs")
        else:
            refresh_all()

    def on_cleanup_demo():
        try:
            with connection, connection.cursor() as cursor:
                cursor.execute("DELETE FROM tariffs WHERE name LIKE 'ЛР5_%'")
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка очистки", format_db_error(error), parent=root)
            return
        append_log("Тестовые тарифы (ЛР5_*) удалены из БД.")
        refresh_all()

    def on_search():
        state["page"] = 1
        refresh()

    def on_reset_search():
        search_var.set("")
        search_col_var.set(ALL_COLUMNS_LABEL)
        state["page"] = 1
        refresh()

    def on_close():
        if state["tx_cursor"] is not None:
            connection.rollback()
            state["tx_cursor"].close()
            state["tx_cursor"] = None
        root.destroy()

    # Привязка событий вкладки 1 и транзакций
    table_combo.bind("<<ComboboxSelected>>", on_table_change)
    search_entry.bind("<Return>", lambda _event: on_search())
    limit_combo.bind("<<ComboboxSelected>>", on_limit_change)
    limit_combo.bind("<Return>", on_limit_change)
    page_entry.bind("<Return>", on_page_submit)
    tree.bind("<<TreeviewSelect>>", on_row_select)
    search_btn.configure(command=on_search)
    reset_btn.configure(command=on_reset_search)
    refresh_btn.configure(command=on_refresh)
    first_btn.configure(command=lambda: go_to_page(1))
    prev_btn.configure(command=lambda: go_to_page(state["page"] - 1))
    next_btn.configure(command=lambda: go_to_page(state["page"] + 1))
    last_btn.configure(command=lambda: go_to_page(state["total_pages"]))
    add_btn.configure(command=on_add)
    update_btn.configure(command=on_update)
    delete_btn.configure(command=on_delete)
    clear_btn.configure(command=clear_form)

    tx_start_btn.configure(command=on_tx_start)
    tx_commit_btn.configure(command=lambda: finish_tx(commit=True))
    tx_rollback_btn.configure(command=lambda: finish_tx(commit=False))
    sp_add_btn.configure(command=on_sp_add)
    sp_rollback_btn.configure(command=on_sp_rollback)
    demo1_btn.configure(command=lambda: run_demo("Метод 1: READ COMMITTED", demo_read_committed))
    demo2_btn.configure(command=lambda: run_demo("Метод 2: REPEATABLE READ", demo_repeatable_read))
    demo3_btn.configure(command=lambda: run_demo("Метод 3: SERIALIZABLE + SAVEPOINT", demo_serializable_savepoints))
    cleanup_btn.configure(command=on_cleanup_demo)

    # Привязка событий вкладки 2 (BLOB)
    blob_tree.bind("<<TreeviewSelect>>", on_blob_row_select)
    blob_scooter_entry.bind("<Return>", lambda _event: inspect_scooter_blobs())
    blob_inspect_btn.configure(command=inspect_scooter_blobs)
    blob_seed_btn.configure(command=on_seed_blobs)
    blob_delete_btn.configure(command=on_delete_blobs)
    blob_refresh_btn.configure(command=refresh_blob_summary)

    img_upload_btn.configure(
        command=lambda: upload_slot_dialog(
            "image",
            "изображение",
            [("Изображения", "*.png *.gif *.jpg *.jpeg *.bmp *.webp"), ("Все файлы", "*.*")],
        )
    )
    img_restore_btn.configure(command=lambda: restore_slot_dialog("image", "изображение"))
    doc_upload_btn.configure(
        command=lambda: upload_slot_dialog(
            "document",
            "документ",
            [("Документы", "*.pdf *.txt *.md *.docx *.xlsx *.csv"), ("Все файлы", "*.*")],
        )
    )
    doc_restore_btn.configure(command=lambda: restore_slot_dialog("document", "документ"))
    ext_upload_btn.configure(
        command=lambda: upload_slot_dialog("extra", "доп. файл", [("Все файлы", "*.*")])
    )
    ext_restore_btn.configure(command=lambda: restore_slot_dialog("extra", "доп. файл"))

    root.protocol("WM_DELETE_WINDOW", on_close)

    def reload_tables(preferred_table=None):
        tables = fetch_tables(connection, tx_cursor=state["tx_cursor"])
        state["tables"] = tables
        table_combo.configure(values=tables)
        if not tables:
            status_var.set("В схеме public нет пользовательских таблиц.")
            return
        if preferred_table and preferred_table in tables:
            target = preferred_table
        elif state["current_table"] in tables:
            target = state["current_table"]
        else:
            target = "scooter_files" if "scooter_files" in tables else tables[0]
        table_var.set(target)
        load_table(target)

    sync_tx_controls()
    reload_tables("scooter_files")
    refresh_blob_summary()
    inspect_scooter_blobs(1)
    return {
        "notebook": notebook,
        "append_log": append_log,
        "refresh_all": refresh_all,
        "reload_tables": reload_tables,
        "state": state,
    }


def main():
    root = tk.Tk()
    sql_dir = Path(__file__).resolve().parents[1] / "sql"
    try:
        with closing(connect_db()) as connection:
            with connection, connection.cursor() as cursor:
                cursor.execute("SELECT version()")
                print(cursor.fetchone()[0])
                cursor.execute((sql_dir / "tariffs.sql").read_text(encoding="utf-8"))
                cursor.execute((sql_dir / "scooter_files.sql").read_text(encoding="utf-8"))
            show_database_browser(root, connection)
            root.mainloop()
    except psycopg2.Error as error:
        messagebox.showerror("PostgreSQL", str(error), parent=root)
        root.destroy()


if __name__ == "__main__":
    main()
