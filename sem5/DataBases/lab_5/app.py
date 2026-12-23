import os
import tkinter as tk
from contextlib import closing
from pathlib import Path
from tkinter import messagebox, ttk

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


def connect_db():
    """Открывает соединение с PostgreSQL (по умолчанию база scooter_labs)."""
    return psycopg2.connect(dbname=os.getenv("PGDATABASE", "scooter_labs"))


def run_in_tx(connection, tx_cursor, fn):
    """Выполняет fn(cursor) либо в новой авто-транзакции (как в ЛР №4), либо внутри открытой tx_cursor."""
    if tx_cursor is None:
        with connection, connection.cursor() as cursor:
            return fn(cursor)

    # Защитный SAVEPOINT не даёт ошибочному запросу перевести всю открытую транзакцию в aborted
    tx_cursor.execute("SAVEPOINT _op_guard")
    try:
        result = fn(tx_cursor)
    except Exception:
        tx_cursor.execute("ROLLBACK TO SAVEPOINT _op_guard")
        tx_cursor.execute("RELEASE SAVEPOINT _op_guard")
        raise
    tx_cursor.execute("RELEASE SAVEPOINT _op_guard")
    return result


# --- Базовые функции ЛР №4 (схема, поиск, пагинация, CRUD по любой таблице) ---


def fetch_tables(connection, tx_cursor=None):
    """Возвращает отсортированный список пользовательских таблиц схемы public."""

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
    """Читает список столбцов (тип, NULL, default) и первичный ключ выбранной таблицы."""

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
    """Собирает безопасный SQL-фильтр ILIKE по одному или всем столбцам таблицы."""
    text = search_text.strip()
    if not text:
        return sql.SQL(""), []
    pattern = f"%{text}%"
    col_names = [col["name"] for col in columns]
    targets = [search_column] if search_column in col_names else col_names
    predicates = [
        sql.SQL("COALESCE({}::text, '') ILIKE %s").format(sql.Identifier(name))
        for name in targets
    ]
    return sql.SQL(" WHERE ") + sql.SQL(" OR ").join(predicates), [pattern] * len(targets)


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
    """Читает строки таблицы с поиском и пагинацией; limit=None загружает все строки."""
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
    """Разбирает значение лимита: целое > 0 или None для режима 'Все'."""
    text = raw_text.strip()
    if text.lower() in ("все", "all", "без лимита"):
        return None
    limit = int(text)
    if limit <= 0:
        raise ValueError
    return limit


def parse_entry_value(raw_text, col_meta):
    """Преобразует текст из поля ввода в значение Python под тип столбца PostgreSQL."""
    text = raw_text.strip()
    udt = col_meta["udt_name"]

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
    """Форматирует значение ячейки для отображения в Treeview."""
    if value is None:
        return "NULL"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def format_for_entry(value):
    """Форматирует значение ячейки для подстановки в поле редактирования."""
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def format_db_error(error):
    """Добавляет понятное пояснение к частым ошибкам ограничений PostgreSQL."""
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
    """Добавляет новую строку в выбранную таблицу."""
    insert_cols = []
    values = []
    for col in columns:
        raw_text = raw_inputs[col["name"]]
        if raw_text.strip() == "" and col["default"] is not None:
            continue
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
    """Обновляет выбранную по первичному ключу строку."""
    set_clauses = []
    values = []
    for col in columns:
        set_clauses.append(sql.SQL("{} = %s").format(sql.Identifier(col["name"])))
        values.append(parse_entry_value(raw_inputs[col["name"]], col))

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
    """Удаляет выбранную по первичному ключу строку."""
    where_clauses = sql.SQL(" AND ").join(
        sql.SQL("{} = %s").format(sql.Identifier(pk)) for pk in pk_columns
    )
    query = sql.SQL("DELETE FROM {} WHERE {}").format(sql.Identifier(table_name), where_clauses)
    run_in_tx(connection, tx_cursor, lambda cursor: cursor.execute(query, pk_values))


# --- Надстройка ЛР №5: 3 метода транзакций с разными уровнями изоляции + SAVEPOINT ---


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

        # Вторая транзакция: меняем цену на 15, затем нарушаем CHECK (> 0)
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
    """Метод 3 (SERIALIZABLE): демонстрация SAVEPOINT, ROLLBACK TO SAVEPOINT и COMMIT."""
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


def show_database_browser(root, connection):
    """Строит окно редактора таблиц (ЛР №4) с панелью транзакций и SAVEPOINT (ЛР №5)."""
    root.title("Аренда самокатов — ЛР №4 + ЛР №5 (CRUD, транзакции и SAVEPOINT)")
    root.geometry("1120x760")
    root.minsize(920, 620)
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)

    panel = ttk.Frame(root, padding=12)
    panel.grid(row=0, column=0, sticky="nsew")
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(2, weight=1)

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
        # Состояние ручной транзакции (ЛР №5)
        "tx_cursor": None,
        "savepoints": [],
        "sp_counter": 0,
    }

    # --- Строка 0: панель ЛР №4 (выбор таблицы и поиск) ---
    toolbar = ttk.Frame(panel)
    toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
    toolbar.columnconfigure(3, weight=1)

    ttk.Label(toolbar, text="Таблица:").grid(row=0, column=0, padx=(0, 4))
    table_var = tk.StringVar()
    table_combo = ttk.Combobox(toolbar, textvariable=table_var, state="readonly", width=13)
    table_combo.grid(row=0, column=1, padx=(0, 10))

    ttk.Label(toolbar, text="Поиск:").grid(row=0, column=2, padx=(0, 4))
    search_var = tk.StringVar()
    search_entry = ttk.Entry(toolbar, textvariable=search_var, width=18)
    search_entry.grid(row=0, column=3, sticky="ew", padx=(0, 6))

    search_col_var = tk.StringVar(value=ALL_COLUMNS_LABEL)
    search_col_combo = ttk.Combobox(toolbar, textvariable=search_col_var, state="readonly", width=14)
    search_col_combo.grid(row=0, column=4, padx=(0, 6))

    search_btn = ttk.Button(toolbar, text="Найти")
    reset_btn = ttk.Button(toolbar, text="Сброс")
    refresh_btn = ttk.Button(toolbar, text="Обновить")
    search_btn.grid(row=0, column=5, padx=(0, 4))
    reset_btn.grid(row=0, column=6, padx=(0, 8))
    refresh_btn.grid(row=0, column=7)

    # --- Строка 1: надстройка ЛР №5 (управление транзакциями, 3 метода и список SAVEPOINT) ---
    tx_frame = ttk.LabelFrame(panel, text="Транзакции, уровни изоляции и SAVEPOINT (ЛР №5)", padding=8)
    tx_frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))
    tx_frame.columnconfigure(0, weight=1)

    tx_left = ttk.Frame(tx_frame)
    tx_left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

    # Полоса ручной транзакции поверх любых таблиц ЛР №4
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

    # Полоса готовых демонстраций 3 методов
    demo_row = ttk.Frame(tx_left)
    demo_row.grid(row=1, column=0, sticky="w", pady=(0, 6))
    ttk.Label(demo_row, text="Демо (3 метода):").grid(row=0, column=0, padx=(0, 6))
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

    # Правый блок панели ЛР №5: бесконечный список точек сохранения (SAVEPOINT)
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

    # --- Строка 2: таблица Treeview с прокруткой ---
    table_frame = ttk.Frame(panel)
    table_frame.grid(row=2, column=0, sticky="nsew")
    table_frame.columnconfigure(0, weight=1)
    table_frame.rowconfigure(0, weight=1)

    tree = ttk.Treeview(table_frame, show="headings", selectmode="browse")
    y_scroll = ttk.Scrollbar(table_frame, orient="vertical", command=tree.yview)
    x_scroll = ttk.Scrollbar(table_frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    y_scroll.grid(row=0, column=1, sticky="ns")
    x_scroll.grid(row=1, column=0, sticky="ew")

    # --- Строка 3: статус, выбор лимита и пагинация ---
    nav_frame = ttk.Frame(panel)
    nav_frame.grid(row=3, column=0, sticky="ew", pady=(6, 6))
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

    # --- Строка 4: форма CRUD слева (ЛР №4) и журнал транзакций справа (ЛР №5) ---
    bottom_frame = ttk.Frame(panel)
    bottom_frame.grid(row=4, column=0, sticky="ew")
    bottom_frame.columnconfigure(0, weight=3)
    bottom_frame.columnconfigure(1, weight=2)

    form_frame = ttk.LabelFrame(bottom_frame, text="Запись (добавление или редактирование выбранной строки)", padding=8)
    form_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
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

    log_frame = ttk.LabelFrame(bottom_frame, text="Журнал транзакций", padding=8)
    log_frame.grid(row=0, column=1, sticky="nsew")
    log_frame.columnconfigure(0, weight=1)
    log_frame.rowconfigure(0, weight=1)

    log_text = tk.Text(log_frame, wrap="word", state="disabled", height=7, width=40)
    log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=log_text.yview)
    log_text.configure(yscrollcommand=log_scroll.set)
    log_text.grid(row=0, column=0, sticky="nsew")
    log_scroll.grid(row=0, column=1, sticky="ns")
    ttk.Button(
        log_frame,
        text="Очистить журнал",
        command=lambda: (
            log_text.configure(state="normal"),
            log_text.delete("1.0", tk.END),
            log_text.configure(state="disabled"),
        ),
    ).grid(row=1, column=0, sticky="e", pady=(6, 0))

    def append_log(*lines):
        log_text.configure(state="normal")
        for line in lines:
            log_text.insert(tk.END, line + "\n")
        log_text.see(tk.END)
        log_text.configure(state="disabled")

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
            grid_row = (index // 2) * 2
            grid_col = index % 2
            fields_frame.columnconfigure(grid_col, weight=1)

            tags = []
            if col["name"] in pk_set:
                tags.append("PK")
            tags.append("text[]" if col["data_type"] == "ARRAY" else col["udt_name"])
            if col["nullable"]:
                tags.append("пусто=NULL")
            label_text = f"{col['name']} ({', '.join(tags)})"

            ttk.Label(fields_frame, text=label_text).grid(
                row=grid_row, column=grid_col, sticky="w", padx=(0, 12), pady=(2, 0)
            )
            entry = ttk.Entry(fields_frame)
            entry.grid(row=grid_row + 1, column=grid_col, sticky="ew", padx=(0, 12), pady=(0, 4))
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
        refresh()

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
            width = 170 if col["udt_name"] in ("text", "_text", "timestamp") else 100
            tree.heading(col["name"], text=col["name"])
            tree.column(col["name"], width=width, minwidth=75, anchor="w")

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
                append_log(f"[Транзакция] Ошибка INSERT (транзакция спасена через SAVEPOINT): {str(error).splitlines()[0]}")
            return
        clear_form()
        if state["tx_cursor"] is not None:
            append_log(f"[Транзакция] INSERT в '{state['current_table']}' (ожидает COMMIT).")
        refresh("Запись добавлена")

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
                append_log(f"[Транзакция] Ошибка UPDATE (транзакция спасена через SAVEPOINT): {str(error).splitlines()[0]}")
            return
        clear_form()
        if state["tx_cursor"] is not None:
            append_log(f"[Транзакция] UPDATE в '{state['current_table']}' (ожидает COMMIT).")
        refresh("Изменения сохранены")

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
                append_log(f"[Транзакция] Ошибка DELETE (транзакция спасена через SAVEPOINT): {str(error).splitlines()[0]}")
            return
        clear_form()
        if state["tx_cursor"] is not None:
            append_log(f"[Транзакция] DELETE в '{state['current_table']}' (ожидает COMMIT).")
        refresh("Запись удалена")

    # --- Обработчики ручной транзакции и бесконечного списка SAVEPOINT (ЛР №5) ---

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
        refresh()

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
        refresh("Откат к " + target)

    def finish_tx(commit):
        cursor = state["tx_cursor"]
        if cursor is None:
            return
        try:
            if commit:
                connection.commit()
                append_log("[COMMIT] Все изменения транзакции сохранены в БД.", "")
                prefix = "Транзакция зафиксирована"
            else:
                connection.rollback()
                append_log("[ROLLBACK] Все изменения транзакции отменены.", "")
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
            refresh(prefix)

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
            refresh()

    def on_cleanup_demo():
        try:
            with connection, connection.cursor() as cursor:
                cursor.execute("DELETE FROM tariffs WHERE name LIKE 'ЛР5_%'")
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка очистки", format_db_error(error), parent=root)
            return
        append_log("Тестовые тарифы (ЛР5_*) удалены из БД.")
        refresh()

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
    root.protocol("WM_DELETE_WINDOW", on_close)

    sync_tx_controls()
    tables = fetch_tables(connection)
    state["tables"] = tables
    table_combo.configure(values=tables)
    if tables:
        default_table = "tariffs" if "tariffs" in tables else tables[0]
        table_var.set(default_table)
        load_table(default_table)
    else:
        status_var.set("В схеме public нет пользовательских таблиц.")


def main():
    root = tk.Tk()
    ddl_path = Path(__file__).resolve().parents[1] / "sql" / "tariffs.sql"
    try:
        with closing(connect_db()) as connection:
            with connection, connection.cursor() as cursor:
                cursor.execute("SELECT version()")
                print(cursor.fetchone()[0])
                cursor.execute(ddl_path.read_text(encoding="utf-8"))
            show_database_browser(root, connection)
            root.mainloop()
    except psycopg2.Error as error:
        messagebox.showerror("PostgreSQL", str(error), parent=root)
        root.destroy()


if __name__ == "__main__":
    main()
