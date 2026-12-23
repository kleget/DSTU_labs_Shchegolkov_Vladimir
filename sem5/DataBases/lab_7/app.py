import random
import re
import sys
import time
import tkinter as tk
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import messagebox, ttk

import psycopg2
from psycopg2 import extensions, extras, sql

# Подключаем родительскую папку DataBases, чтобы переиспользовать ЛР №4–№6 как базу без дублирования кода
DATABASES_DIR = Path(__file__).resolve().parents[1]
if str(DATABASES_DIR) not in sys.path:
    sys.path.insert(0, str(DATABASES_DIR))

from lab_6 import app as lab6_app  # noqa: E402

PART_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,60}$")
ROW_COUNT_OPTIONS = ("20000", "50000", "100000", "200000")
DEFAULT_ROWS = 100000
DEFAULT_FROM = "2025-04-01"
DEFAULT_TO = "2025-05-01"


# =====================================================================
# БЛОК 1. Генерация большого объёма поездок (Этап 4)
# =====================================================================


def generate_random_rides(row_count, seed=42):
    """Генерирует поток случайных поездок самокатов, равномерно распределённых по 2025 году."""
    rng = random.Random(seed)
    start_year = datetime(2025, 1, 1, 0, 0, 0)
    seconds_in_year = 365 * 24 * 3600
    tariffs = (("Базовый", 5), ("Студенческий", 7), ("Комфорт", 8))

    for _ in range(row_count):
        started_at = start_year + timedelta(seconds=rng.randrange(seconds_in_year))
        user_id = rng.randint(1, 10000)
        scooter_id = rng.randint(1, 5000)
        tariff_name, rate = rng.choice(tariffs)
        duration_min = rng.randint(3, 60)
        total_cost = round(duration_min * rate * rng.uniform(0.95, 1.05), 2)
        yield (started_at, user_id, scooter_id, tariff_name, duration_min, total_cost)


def populate_partition_tables(connection, row_count=DEFAULT_ROWS, batch_size=5000):
    """Очищает и наполняет одинаковыми данными rides_plain и rides_partitioned для честного сравнения."""
    started = time.perf_counter()
    connection.rollback()

    with connection, connection.cursor() as cursor:
        cursor.execute("TRUNCATE TABLE rides_plain, rides_partitioned RESTART IDENTITY")

        plain_sql = (
            "INSERT INTO rides_plain "
            "(started_at, user_id, scooter_id, tariff_name, duration_min, total_cost) VALUES %s"
        )
        part_sql = (
            "INSERT INTO rides_partitioned "
            "(started_at, user_id, scooter_id, tariff_name, duration_min, total_cost) VALUES %s"
        )

        batch = []
        for record in generate_random_rides(row_count):
            batch.append(record)
            if len(batch) >= batch_size:
                extras.execute_values(cursor, plain_sql, batch, page_size=batch_size)
                extras.execute_values(cursor, part_sql, batch, page_size=batch_size)
                batch.clear()
        if batch:
            extras.execute_values(cursor, plain_sql, batch, page_size=len(batch))
            extras.execute_values(cursor, part_sql, batch, page_size=len(batch))

        cursor.execute("ANALYZE rides_plain")
        cursor.execute("ANALYZE rides_partitioned")

    return row_count, time.perf_counter() - started


# =====================================================================
# БЛОК 2. Инспектор партиций и дочерних индексов (Этапы 3, 6)
# =====================================================================


def fetch_partitions_info(connection):
    """Возвращает список всех партиций rides_partitioned: границы, число строк, размер и физические индексы."""
    with connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                c.relname AS partition_name,
                pg_get_expr(c.relpartbound, c.oid) AS bounds,
                pg_size_pretty(pg_relation_size(c.oid)) AS table_size,
                COALESCE(
                    (
                        SELECT string_agg(indexname, ', ' ORDER BY indexname)
                        FROM pg_indexes
                        WHERE schemaname = 'public' AND tablename = c.relname
                    ),
                    'нет'
                ) AS indexes
            FROM pg_inherits i
            JOIN pg_class c ON c.oid = i.inhrelid
            JOIN pg_class p ON p.oid = i.inhparent
            WHERE p.relname = 'rides_partitioned'
            ORDER BY c.relname
            """
        )
        raw_parts = cursor.fetchall()

        results = []
        for part_name, bounds, table_size, indexes in raw_parts:
            cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(part_name)))
            row_count = cursor.fetchone()[0]
            results.append(
                {
                    "name": part_name,
                    "bounds": bounds,
                    "rows": row_count,
                    "size": table_size,
                    "indexes": indexes,
                }
            )
    return results


def fetch_table_row_counts(connection):
    """Возвращает общее число строк в rides_plain и rides_partitioned."""
    with connection, connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM rides_plain")
        plain_cnt = cursor.fetchone()[0]
        cursor.execute("SELECT count(*) FROM rides_partitioned")
        part_cnt = cursor.fetchone()[0]
    return plain_cnt, part_cnt


# =====================================================================
# БЛОК 3. Анализ Partition Pruning и индексов через EXPLAIN ANALYZE (Этапы 5 и 6)
# =====================================================================


def _walk_plan_node(node, scanned_relations, scan_types):
    """Рекурсивно обходит JSON-дерево плана PostgreSQL и собирает сканы, партиции и буферы."""
    node_type = node.get("Node Type", "")
    relation = node.get("Relation Name")
    if relation and relation not in scanned_relations:
        scanned_relations.append(relation)
    if "Scan" in node_type and node_type not in scan_types:
        scan_types.append(node_type)

    buffers = node.get("Shared Hit Blocks", 0) + node.get("Shared Read Blocks", 0)
    # В PostgreSQL в JSON-плане буферы родительского узла включают буферы дочерних узлов,
    # поэтому берём значение у корня, а рекурсией собираем только имена отношений и типы сканов.
    for child in node.get("Plans", []):
        _walk_plan_node(child, scanned_relations, scan_types)
    return buffers


def explain_range_query(connection, table_name, date_from, date_to):
    """Выполняет EXPLAIN (ANALYZE, BUFFERS) для выборки по диапазону started_at."""
    table_id = sql.Identifier(table_name)
    json_query = sql.SQL(
        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "
        "SELECT * FROM {} WHERE started_at >= %s AND started_at < %s"
    ).format(table_id)
    text_query = sql.SQL(
        "EXPLAIN (ANALYZE, BUFFERS) "
        "SELECT * FROM {} WHERE started_at >= %s AND started_at < %s"
    ).format(table_id)

    with connection, connection.cursor() as cursor:
        cursor.execute(json_query, (date_from, date_to))
        plan_doc = cursor.fetchone()[0][0]

        cursor.execute(text_query, (date_from, date_to))
        plan_text = "\n".join(row[0] for row in cursor.fetchall())

    root_plan = plan_doc["Plan"]
    scanned_relations = []
    scan_types = []
    total_buffers = _walk_plan_node(root_plan, scanned_relations, scan_types)

    return {
        "table": table_name,
        "execution_ms": float(plan_doc.get("Execution Time", 0.0)),
        "planning_ms": float(plan_doc.get("Planning Time", 0.0)),
        "actual_rows": int(root_plan.get("Actual Rows", 0)),
        "buffers": int(total_buffers),
        "scanned_relations": scanned_relations,
        "scan_types": scan_types,
        "plan_text": plan_text,
    }


def create_partition_index(connection):
    """Этап 6: создаёт индекс по started_at на родительской таблице (PG автоматически создаёт дочерние)."""
    with connection, connection.cursor() as cursor:
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_rides_part_started_at ON rides_partitioned (started_at)")
        cursor.execute("ANALYZE rides_partitioned")


def drop_partition_index(connection):
    """Удаляет индекс idx_rides_part_started_at со всех партиций для сравнения без индекса."""
    with connection, connection.cursor() as cursor:
        cursor.execute("DROP INDEX IF EXISTS idx_rides_part_started_at")
        cursor.execute("ANALYZE rides_partitioned")


def run_three_way_benchmark(connection, date_from=DEFAULT_FROM, date_to=DEFAULT_TO):
    """Сравнивает 3 режима на одном запросе: rides_plain, rides_partitioned (pruning), rides_partitioned + индекс."""
    # 1. Обычная таблица без индекса по started_at
    plain_metrics = explain_range_query(connection, "rides_plain", date_from, date_to)
    plain_metrics["label"] = "1. rides_plain (без партиций)"

    # 2. Партиционированная таблица без индекса по started_at — чистый эффект Partition Pruning
    drop_partition_index(connection)
    pruning_metrics = explain_range_query(connection, "rides_partitioned", date_from, date_to)
    pruning_metrics["label"] = "2. rides_partitioned (Pruning)"

    # 3. Партиционированная таблица + индекс по started_at — Pruning + Index/Bitmap Scan
    create_partition_index(connection)
    indexed_metrics = explain_range_query(connection, "rides_partitioned", date_from, date_to)
    indexed_metrics["label"] = "3. rides_partitioned + индекс"

    return [plain_metrics, pruning_metrics, indexed_metrics]


# =====================================================================
# БЛОК 4. Жизненный цикл, восстановление потерянной партиции и обслуживание (Этап 7)
# =====================================================================


def add_partition(connection, part_name, date_from, date_to):
    """Добавляет новую RANGE-партицию к rides_partitioned."""
    clean_name = part_name.strip().lower()
    if not PART_NAME_RE.match(clean_name):
        raise ValueError("Имя партиции должно начинаться с латинской буквы и содержать только a-z, 0-9, _.")
    query = sql.SQL(
        "CREATE TABLE IF NOT EXISTS {} PARTITION OF rides_partitioned FOR VALUES FROM (%s) TO (%s)"
    ).format(sql.Identifier(clean_name))
    with connection, connection.cursor() as cursor:
        cursor.execute(query, (date_from, date_to))
    return clean_name


def drop_partition(connection, part_name):
    """Мгновенно удаляет указанную дочернюю партицию rides_partitioned (проверяя её в pg_inherits)."""
    existing = {p["name"] for p in fetch_partitions_info(connection)}
    if part_name not in existing:
        raise ValueError(f"Партиция '{part_name}' не принадлежит таблице rides_partitioned.")
    with connection, connection.cursor() as cursor:
        cursor.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(part_name)))


def simulate_loss_and_restore_partition(connection, part_name="rides_2025_q4"):
    """Этап 7: симулирует потерю партиции (DETACH + DROP) и восстанавливает её из резервной копии (ATTACH)."""
    parts = {p["name"]: p for p in fetch_partitions_info(connection)}
    if part_name not in parts:
        raise ValueError(f"Партиция '{part_name}' не найдена среди дочерних секций rides_partitioned.")

    bounds_expr = parts[part_name]["bounds"]
    part_id = sql.Identifier(part_name)
    bak_id = sql.Identifier(f"{part_name}_recovery_bak")
    logs = []

    with connection, connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM rides_partitioned")
        before_total = cursor.fetchone()[0]
        cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(part_id))
        part_rows = cursor.fetchone()[0]
        logs.append(f"1. До сбоя: всего в rides_partitioned = {before_total}, в {part_name} = {part_rows}.")

        # Шаг 1: резервная копия данных секции (имитация бэкапа pg_dump)
        cursor.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(bak_id))
        cursor.execute(sql.SQL("CREATE TABLE {} AS SELECT * FROM {}").format(bak_id, part_id))
        logs.append(f"2. Создана резервная копия секции ({part_rows} строк).")

        # Шаг 2: имитация потери партиции (отсоединение и удаление)
        cursor.execute(sql.SQL("ALTER TABLE rides_partitioned DETACH PARTITION {}").format(part_id))
        cursor.execute(sql.SQL("DROP TABLE {}").format(part_id))
        cursor.execute("SELECT count(*) FROM rides_partitioned")
        during_loss = cursor.fetchone()[0]
        logs.append(f"3. Потеря секции (DETACH + DROP {part_name}): осталось {during_loss} строк.")

        # Шаг 3: восстановление таблицы, заливка из бэкапа и обратное подключение (ATTACH PARTITION)
        cursor.execute(
            sql.SQL(
                "CREATE TABLE {} (LIKE rides_partitioned INCLUDING DEFAULTS INCLUDING CONSTRAINTS)"
            ).format(part_id)
        )
        cursor.execute(sql.SQL("INSERT INTO {} SELECT * FROM {}").format(part_id, bak_id))
        # bounds_expr взят напрямую из системного каталога pg_get_expr(relpartbound, oid)
        cursor.execute(
            sql.SQL("ALTER TABLE rides_partitioned ATTACH PARTITION {} ").format(part_id)
            + sql.SQL(bounds_expr)
        )
        cursor.execute(sql.SQL("DROP TABLE {}").format(bak_id))

        cursor.execute("SELECT count(*) FROM rides_partitioned")
        after_total = cursor.fetchone()[0]
        logs.append(
            f"4. Восстановление (CREATE + INSERT + ATTACH PARTITION): снова {after_total} строк "
            f"(потеряно {before_total - after_total})."
        )
    return logs


def run_reindex_and_vacuum(connection):
    """Этап 7: выполняет REINDEX и VACUUM ANALYZE (в режиме AUTOCOMMIT, т.к. VACUUM нельзя запускать в транзакции)."""
    connection.rollback()
    connection.set_isolation_level(extensions.ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with connection.cursor() as cursor:
            t0 = time.perf_counter()
            cursor.execute("REINDEX TABLE rides_partitioned")
            cursor.execute("VACUUM ANALYZE rides_partitioned")
            cursor.execute("VACUUM ANALYZE rides_plain")
            elapsed_ms = (time.perf_counter() - t0) * 1000
    finally:
        connection.set_isolation_level(extensions.ISOLATION_LEVEL_READ_COMMITTED)
    return elapsed_ms


# =====================================================================
# БЛОК 5. Вкладка GUI для ЛР №7 (подключается поверх окна ЛР №4–№6)
# =====================================================================


def draw_benchmark_chart(canvas, results):
    """Рисует на tk.Canvas сравнительную диаграмму времени выполнения (мс) и прочитанных буферов."""
    canvas.delete("all")
    width = max(420, canvas.winfo_width())
    height = max(210, canvas.winfo_height())

    if not results:
        canvas.create_text(
            width // 2,
            height // 2,
            text="Нажмите «2. Сравнить 3 режима (EXPLAIN)»,\nчтобы построить график ускорения.",
            justify="center",
            fill="#555555",
        )
        return

    canvas.create_text(12, 14, anchor="w", text="Сравнение Execution Time (мс) и буферов (меньше — лучше)", font=("TkDefaultFont", 10, "bold"))

    max_ms = max(max(r["execution_ms"] for r in results), 0.01)
    baseline_ms = max(results[0]["execution_ms"], 0.001)
    colors = ("#d9534f", "#f0ad4e", "#5cb85c")

    bar_left = 16
    bar_max_w = max(140, width - 190)
    y = 38
    row_step = 56

    for idx, item in enumerate(results):
        ms = item["execution_ms"]
        bufs = item["buffers"]
        scans = ", ".join(item["scan_types"]) or "—"
        parts = ", ".join(item["scanned_relations"]) or "—"
        speedup = baseline_ms / max(ms, 0.001)
        speed_txt = "база 1.0×" if idx == 0 else f"быстрее в {speedup:.1f}×"

        canvas.create_text(
            bar_left,
            y,
            anchor="w",
            text=f"{item['label']}  [{scans}]  |  табл.: {parts}",
            font=("TkDefaultFont", 9),
        )
        bar_w = max(6, int((ms / max_ms) * bar_max_w))
        canvas.create_rectangle(bar_left, y + 12, bar_left + bar_w, y + 32, fill=colors[idx % len(colors)], outline="")
        canvas.create_text(
            bar_left + bar_w + 8,
            y + 22,
            anchor="w",
            text=f"{ms:.2f} мс  ({bufs} бл., {speed_txt})",
            font=("TkDefaultFont", 9, "bold"),
        )
        y += row_step


def attach_partitioning_tab(root, connection, browser_ctx):
    """Добавляет 3-ю вкладку ЛР №7 (партиционирование, EXPLAIN ANALYZE, график и восстановление) к окну ЛР №6."""
    notebook = browser_ctx["notebook"]
    append_log = browser_ctx["append_log"]
    reload_tables = browser_ctx["reload_tables"]
    shared_state = browser_ctx["state"]

    root.title("Аренда самокатов — ЛР №4 + №5 + №6 + №7 (CRUD, транзакции, BLOB и Table Partitioning)")

    tab_part = ttk.Frame(notebook, padding=8)
    notebook.add(tab_part, text="3. Партиционирование таблиц и EXPLAIN (ЛР №7)")
    tab_part.columnconfigure(0, weight=3)
    tab_part.columnconfigure(1, weight=2)
    tab_part.rowconfigure(2, weight=1)
    tab_part.rowconfigure(3, weight=1)

    last_results = {"items": []}

    def guard_no_open_tx():
        if shared_state.get("tx_cursor") is not None:
            messagebox.showwarning(
                "Открыта ручная транзакция",
                "Сначала завершите (COMMIT или ROLLBACK) открытую ручную транзакцию в верхней панели ЛР №5.",
                parent=root,
            )
            return False
        return True

    # --- Строка 0: генерация данных (Этап 4) и запуск сравнения EXPLAIN ANALYZE (Этапы 5 и 6) ---
    row_bench = ttk.Frame(tab_part)
    row_bench.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))

    ttk.Label(row_bench, text="Строк для генерации:").grid(row=0, column=0, padx=(0, 4))
    rows_var = tk.StringVar(value=str(DEFAULT_ROWS))
    rows_combo = ttk.Combobox(row_bench, textvariable=rows_var, values=ROW_COUNT_OPTIONS, width=8)
    rows_combo.grid(row=0, column=1, padx=(0, 6))
    gen_btn = ttk.Button(row_bench, text="1. Сгенерировать данные")
    gen_btn.grid(row=0, column=2, padx=(0, 12))

    ttk.Label(row_bench, text="Период:").grid(row=0, column=3, padx=(0, 4))
    from_var = tk.StringVar(value=DEFAULT_FROM)
    to_var = tk.StringVar(value=DEFAULT_TO)
    ttk.Entry(row_bench, textvariable=from_var, width=11).grid(row=0, column=4, padx=(0, 4))
    ttk.Label(row_bench, text="—").grid(row=0, column=5, padx=(0, 4))
    ttk.Entry(row_bench, textvariable=to_var, width=11).grid(row=0, column=6, padx=(0, 6))

    bench_btn = ttk.Button(row_bench, text="2. Сравнить 3 режима (EXPLAIN)")
    bench_btn.grid(row=0, column=7)

    # --- Строка 1: индексы, жизненный цикл, восстановление и обслуживание (Этапы 6 и 7) ---
    row_ops = ttk.Frame(tab_part)
    row_ops.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))

    idx_create_btn = ttk.Button(row_ops, text="Создать индекс (started_at)")
    idx_drop_btn = ttk.Button(row_ops, text="Удалить индекс")
    add_q1_btn = ttk.Button(row_ops, text="+ Партиция 2026 Q1")
    drop_sel_btn = ttk.Button(row_ops, text="Удалить выбранную")
    recover_btn = ttk.Button(row_ops, text="Потеря и восстановление Q4")
    maint_btn = ttk.Button(row_ops, text="REINDEX + VACUUM ANALYZE")
    refresh_parts_btn = ttk.Button(row_ops, text="Обновить")

    idx_create_btn.grid(row=0, column=0, padx=(0, 4))
    idx_drop_btn.grid(row=0, column=1, padx=(0, 10))
    add_q1_btn.grid(row=0, column=2, padx=(0, 4))
    drop_sel_btn.grid(row=0, column=3, padx=(0, 10))
    recover_btn.grid(row=0, column=4, padx=(0, 4))
    maint_btn.grid(row=0, column=5, padx=(0, 8))
    refresh_parts_btn.grid(row=0, column=6)

    # --- Строка 2: слева таблица партиций и их индексов, справа график производительности ---
    parts_wrap = ttk.LabelFrame(tab_part, text="Секции (партиции) rides_partitioned и их физические индексы", padding=6)
    parts_wrap.grid(row=2, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
    parts_wrap.columnconfigure(0, weight=1)
    parts_wrap.rowconfigure(0, weight=1)

    p_cols = ("name", "bounds", "rows", "size", "indexes")
    part_tree = ttk.Treeview(parts_wrap, columns=p_cols, show="headings", selectmode="browse", height=6)
    for cid, title, width in (
        ("name", "Партиция", 120),
        ("bounds", "Границы RANGE", 230),
        ("rows", "Строк", 75),
        ("size", "Размер", 75),
        ("indexes", "Физические индексы", 210),
    ):
        part_tree.heading(cid, text=title)
        part_tree.column(cid, width=width, minwidth=60, anchor="w")

    pt_y = ttk.Scrollbar(parts_wrap, orient="vertical", command=part_tree.yview)
    pt_x = ttk.Scrollbar(parts_wrap, orient="horizontal", command=part_tree.xview)
    part_tree.configure(yscrollcommand=pt_y.set, xscrollcommand=pt_x.set)
    part_tree.grid(row=0, column=0, sticky="nsew")
    pt_y.grid(row=0, column=1, sticky="ns")
    pt_x.grid(row=1, column=0, sticky="ew")

    totals_var = tk.StringVar(value="Строк: rides_plain = 0 | rides_partitioned = 0")
    ttk.Label(parts_wrap, textvariable=totals_var).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

    chart_wrap = ttk.LabelFrame(tab_part, text="Визуализация ускорения (Partition Pruning + индекс)", padding=6)
    chart_wrap.grid(row=2, column=1, sticky="nsew", pady=(0, 8))
    chart_wrap.columnconfigure(0, weight=1)
    chart_wrap.rowconfigure(0, weight=1)

    chart_canvas = tk.Canvas(chart_wrap, bg="#ffffff", height=215, highlightthickness=1, highlightbackground="#cccccc")
    chart_canvas.grid(row=0, column=0, sticky="nsew")

    # --- Строка 3: подробный вывод планов EXPLAIN (ANALYZE, BUFFERS) ---
    plan_wrap = ttk.LabelFrame(tab_part, text="Планы выполнения EXPLAIN (ANALYZE, BUFFERS) и результаты этапов", padding=6)
    plan_wrap.grid(row=3, column=0, columnspan=2, sticky="nsew")
    plan_wrap.columnconfigure(0, weight=1)
    plan_wrap.rowconfigure(0, weight=1)

    plan_text = tk.Text(plan_wrap, wrap="none", height=9, state="disabled", font=("Menlo", 10))
    plan_y = ttk.Scrollbar(plan_wrap, orient="vertical", command=plan_text.yview)
    plan_x = ttk.Scrollbar(plan_wrap, orient="horizontal", command=plan_text.xview)
    plan_text.configure(yscrollcommand=plan_y.set, xscrollcommand=plan_x.set)
    plan_text.grid(row=0, column=0, sticky="nsew")
    plan_y.grid(row=0, column=1, sticky="ns")
    plan_x.grid(row=1, column=0, sticky="ew")

    def set_plan_output(text):
        plan_text.configure(state="normal")
        plan_text.delete("1.0", tk.END)
        plan_text.insert(tk.END, text)
        plan_text.configure(state="disabled")

    def refresh_partitions():
        try:
            parts = fetch_partitions_info(connection)
            plain_cnt, part_cnt = fetch_table_row_counts(connection)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка чтения партиций", str(error), parent=root)
            return

        part_tree.delete(*part_tree.get_children())
        for item in parts:
            part_tree.insert(
                "",
                "end",
                values=(item["name"], item["bounds"], item["rows"], item["size"], item["indexes"]),
            )
        totals_var.set(
            f"Строк: rides_plain = {plain_cnt} | rides_partitioned = {part_cnt} | секций: {len(parts)}"
        )

    def on_generate():
        if not guard_no_open_tx():
            return
        try:
            count = int(rows_var.get().strip())
            if count <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Проверь ввод", "Введите целое число строк больше 0.", parent=root)
            return

        root.configure(cursor="watch")
        root.update_idletasks()
        try:
            inserted, elapsed = populate_partition_tables(connection, count)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка генерации", str(error), parent=root)
            return
        finally:
            root.configure(cursor="")

        msg = (
            f"[ЛР №7] Сгенерировано и вставлено {inserted} поездок в rides_plain и rides_partitioned "
            f"за {elapsed:.2f} с (выполнен ANALYZE)."
        )
        append_log(msg)
        set_plan_output(msg + "\nТеперь нажмите «2. Сравнить 3 режима (EXPLAIN)».")
        refresh_partitions()

    def on_benchmark():
        if not guard_no_open_tx():
            return
        d_from = from_var.get().strip()
        d_to = to_var.get().strip()
        root.configure(cursor="watch")
        root.update_idletasks()
        try:
            results = run_three_way_benchmark(connection, d_from, d_to)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка EXPLAIN", str(error), parent=root)
            return
        finally:
            root.configure(cursor="")

        last_results["items"] = results
        draw_benchmark_chart(chart_canvas, results)
        refresh_partitions()

        blocks = [f"Диапазон фильтра: started_at >= '{d_from}' AND started_at < '{d_to}'\n"]
        for r in results:
            blocks.append(
                f"=== {r['label']} ===\n"
                f"Время: {r['execution_ms']:.3f} мс (план: {r['planning_ms']:.3f} мс) | "
                f"Строк: {r['actual_rows']} | Буферы (8 КБ): {r['buffers']} | "
                f"Сканы: {', '.join(r['scan_types'])} | Затронутые таблицы: {', '.join(r['scanned_relations'])}\n"
                f"{r['plan_text']}\n"
            )
        set_plan_output("\n".join(blocks))
        append_log(
            f"[ЛР №7 EXPLAIN] plain={results[0]['execution_ms']:.2f} мс ({results[0]['buffers']} бл.) | "
            f"pruning={results[1]['execution_ms']:.2f} мс ({results[1]['buffers']} бл.) | "
            f"pruning+index={results[2]['execution_ms']:.2f} мс ({results[2]['buffers']} бл.)."
        )

    def on_create_idx():
        if not guard_no_open_tx():
            return
        try:
            create_partition_index(connection)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка индекса", str(error), parent=root)
            return
        append_log("[ЛР №7] Создан индекс idx_rides_part_started_at на rides_partitioned (и всех секциях).")
        refresh_partitions()

    def on_drop_idx():
        if not guard_no_open_tx():
            return
        try:
            drop_partition_index(connection)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка удаления индекса", str(error), parent=root)
            return
        append_log("[ЛР №7] Удалён индекс idx_rides_part_started_at.")
        refresh_partitions()

    def on_add_2026_q1():
        if not guard_no_open_tx():
            return
        try:
            name = add_partition(connection, "rides_2026_q1", "2026-01-01 00:00:00", "2026-04-01 00:00:00")
        except (ValueError, psycopg2.Error) as error:
            messagebox.showerror("Ошибка добавления партиции", str(error), parent=root)
            return
        append_log(f"[ЛР №7] Добавлена новая партиция {name} [2026-01-01 .. 2026-04-01).")
        refresh_partitions()
        reload_tables()

    def on_drop_selected():
        if not guard_no_open_tx():
            return
        sel = part_tree.selection()
        if not sel:
            messagebox.showwarning("Выбор партиции", "Выберите партицию в таблице слева.", parent=root)
            return
        part_name = part_tree.item(sel[0], "values")[0]
        if not messagebox.askyesno(
            "Удаление партиции",
            f"Удалить секцию '{part_name}' целиком (DROP TABLE {part_name})?",
            parent=root,
        ):
            return
        try:
            drop_partition(connection, part_name)
        except (ValueError, psycopg2.Error) as error:
            messagebox.showerror("Ошибка удаления", str(error), parent=root)
            return
        append_log(f"[ЛР №7] Партиция {part_name} мгновенно удалена через DROP TABLE.")
        refresh_partitions()
        reload_tables()

    def on_recover_q4():
        if not guard_no_open_tx():
            return
        try:
            logs = simulate_loss_and_restore_partition(connection, "rides_2025_q4")
        except (ValueError, psycopg2.Error) as error:
            messagebox.showerror("Ошибка восстановления", str(error), parent=root)
            return
        append_log("[ЛР №7 Восстановление Q4]", *logs)
        set_plan_output("=== Этап 7: Имитация потери и восстановления партиции rides_2025_q4 ===\n" + "\n".join(logs))
        refresh_partitions()

    def on_maintenance():
        if not guard_no_open_tx():
            return
        root.configure(cursor="watch")
        root.update_idletasks()
        try:
            elapsed_ms = run_reindex_and_vacuum(connection)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка обслуживания", str(error), parent=root)
            return
        finally:
            root.configure(cursor="")
        msg = f"[ЛР №7] Выполнены REINDEX TABLE rides_partitioned и VACUUM ANALYZE за {elapsed_ms:.1f} мс."
        append_log(msg)
        set_plan_output(msg)
        refresh_partitions()

    gen_btn.configure(command=on_generate)
    bench_btn.configure(command=on_benchmark)
    idx_create_btn.configure(command=on_create_idx)
    idx_drop_btn.configure(command=on_drop_idx)
    add_q1_btn.configure(command=on_add_2026_q1)
    drop_sel_btn.configure(command=on_drop_selected)
    recover_btn.configure(command=on_recover_q4)
    maint_btn.configure(command=on_maintenance)
    refresh_parts_btn.configure(command=refresh_partitions)
    chart_canvas.bind("<Configure>", lambda _e: draw_benchmark_chart(chart_canvas, last_results["items"]))

    notebook.select(tab_part)
    refresh_partitions()
    draw_benchmark_chart(chart_canvas, [])
    return tab_part


def main():
    root = tk.Tk()
    sql_dir = DATABASES_DIR / "sql"
    try:
        with closing(lab6_app.connect_db()) as connection:
            with connection, connection.cursor() as cursor:
                cursor.execute("SELECT version()")
                print(cursor.fetchone()[0])
                cursor.execute((sql_dir / "tariffs.sql").read_text(encoding="utf-8"))
                cursor.execute((sql_dir / "scooter_files.sql").read_text(encoding="utf-8"))
                cursor.execute((sql_dir / "rides_partitioning.sql").read_text(encoding="utf-8"))
            browser_ctx = lab6_app.show_database_browser(root, connection)
            attach_partitioning_tab(root, connection, browser_ctx)
            root.mainloop()
    except psycopg2.Error as error:
        messagebox.showerror("PostgreSQL", str(error), parent=root)
        root.destroy()


if __name__ == "__main__":
    main()
