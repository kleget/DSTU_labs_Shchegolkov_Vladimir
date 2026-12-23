import os
import tkinter as tk
from contextlib import closing
from pathlib import Path
from tkinter import messagebox, ttk

import psycopg2
from psycopg2 import sql

DEFAULT_LIMIT = 200
LIMIT_OPTIONS = ("100", "200", "500", "1000", "5000", "Все")
ALL_COLUMNS_LABEL = "Все столбцы"


def fetch_tables(connection):
    """Возвращает отсортированный список пользовательских таблиц схемы public."""
    with connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name
            """
        )
        return [row[0] for row in cursor.fetchall()]


def fetch_table_meta(connection, table_name):
    """Читает список столбцов (тип, NULL, default) и первичный ключ выбранной таблицы."""
    with connection, connection.cursor() as cursor:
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

    with connection, connection.cursor() as cursor:
        cursor.execute(count_query, params)
        total_count = cursor.fetchone()[0]
        cursor.execute(data_query, data_params)
        rows = cursor.fetchall()
    return rows, total_count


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


def insert_row(connection, table_name, columns, raw_inputs):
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

    with connection, connection.cursor() as cursor:
        cursor.execute(query, values)


def update_row(connection, table_name, columns, pk_columns, old_pk_values, raw_inputs):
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
    with connection, connection.cursor() as cursor:
        cursor.execute(query, [*values, *old_pk_values])


def delete_row(connection, table_name, pk_columns, pk_values):
    """Удаляет выбранную по первичному ключу строку."""
    where_clauses = sql.SQL(" AND ").join(
        sql.SQL("{} = %s").format(sql.Identifier(pk)) for pk in pk_columns
    )
    query = sql.SQL("DELETE FROM {} WHERE {}").format(sql.Identifier(table_name), where_clauses)
    with connection, connection.cursor() as cursor:
        cursor.execute(query, pk_values)


def show_database_browser(root, connection):
    """Строит окно просмотра, поиска и редактирования всех таблиц PostgreSQL."""
    root.title("Аренда самокатов — редактор таблиц PostgreSQL")
    root.geometry("980x660")
    root.minsize(780, 520)
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)

    panel = ttk.Frame(root, padding=12)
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
    }

    # --- Верхняя панель: выбор таблицы и поиск ---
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
    search_btn.grid(row=0, column=5, padx=(0, 4))
    reset_btn = ttk.Button(toolbar, text="Сброс")
    reset_btn.grid(row=0, column=6, padx=(0, 8))
    refresh_btn = ttk.Button(toolbar, text="Обновить")
    refresh_btn.grid(row=0, column=7)

    # --- Центр: таблица Treeview с прокруткой ---
    table_frame = ttk.Frame(panel)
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

    # --- Строка состояния, лимит и постраничная навигация ---
    nav_frame = ttk.Frame(panel)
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

    # --- Нижняя панель: динамическая форма редактирования ---
    form_frame = ttk.LabelFrame(panel, text="Запись (добавление или редактирование выбранной строки)", padding=10)
    form_frame.grid(row=3, column=0, sticky="ew")
    fields_frame = ttk.Frame(form_frame)
    fields_frame.grid(row=0, column=0, sticky="ew")
    form_frame.columnconfigure(0, weight=1)

    actions_frame = ttk.Frame(form_frame)
    actions_frame.grid(row=1, column=0, sticky="w", pady=(10, 0))
    add_btn = ttk.Button(actions_frame, text="Добавить")
    update_btn = ttk.Button(actions_frame, text="Сохранить изменения", state="disabled")
    delete_btn = ttk.Button(actions_frame, text="Удалить", state="disabled")
    clear_btn = ttk.Button(actions_frame, text="Очистить форму")
    add_btn.grid(row=0, column=0, padx=(0, 6))
    update_btn.grid(row=0, column=1, padx=(0, 6))
    delete_btn.grid(row=0, column=2, padx=(0, 6))
    clear_btn.grid(row=0, column=3)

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
            # Размещаем поля в 2 колонки (по 2 поля в ряду), чтобы форма оставалась компактной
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
            )
            # Если после удаления текущая страница оказалась за пределом, возвращаемся на последнюю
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

        if total == 0:
            count_text = f"Таблица «{table_name}»: записей нет (0)"
        elif limit is None:
            count_text = f"Таблица «{table_name}»: показаны все {len(rows)} из {total}"
        else:
            start_num = offset + 1
            end_num = offset + len(rows)
            count_text = f"Таблица «{table_name}»: строки {start_num}–{end_num} из {total}"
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
            columns, pk_columns = fetch_table_meta(connection, table_name)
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
            width = 180 if col["udt_name"] in ("text", "_text", "timestamp") else 110
            tree.heading(col["name"], text=col["name"])
            tree.column(col["name"], width=width, minwidth=80, anchor="w")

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
            insert_row(connection, state["current_table"], state["columns"], collect_inputs())
        except ValueError as error:
            messagebox.showerror("Проверь ввод", str(error), parent=root)
            return
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка добавления", format_db_error(error), parent=root)
            return
        clear_form()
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
            )
        except ValueError as error:
            messagebox.showerror("Проверь ввод", str(error), parent=root)
            return
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка обновления", format_db_error(error), parent=root)
            return
        clear_form()
        refresh("Изменения сохранены")

    def on_delete():
        if state["selected_pk"] is None or not state["pk_columns"]:
            messagebox.showwarning("Не выбрана строка", "Выберите строку в таблице для удаления.", parent=root)
            return
        if not messagebox.askyesno("Удаление записи", "Удалить выбранную строку из базы данных?", parent=root):
            return
        try:
            delete_row(connection, state["current_table"], state["pk_columns"], state["selected_pk"])
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка удаления", format_db_error(error), parent=root)
            return
        clear_form()
        refresh("Запись удалена")

    def on_search():
        state["page"] = 1
        refresh()

    def on_reset_search():
        search_var.set("")
        search_col_var.set(ALL_COLUMNS_LABEL)
        state["page"] = 1
        refresh()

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
        with closing(psycopg2.connect(dbname=os.getenv("PGDATABASE", "scooter_labs"))) as connection:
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
