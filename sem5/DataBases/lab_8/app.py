import json
import sys
import threading
import tkinter as tk
from contextlib import closing
from pathlib import Path
from tkinter import messagebox, ttk

import psycopg2
from werkzeug.serving import make_server

DATABASES_DIR = Path(__file__).resolve().parents[1]
if str(DATABASES_DIR) not in sys.path:
    sys.path.insert(0, str(DATABASES_DIR))

from lab_6 import app as lab6_app  # noqa: E402
from lab_7 import app as lab7_app  # noqa: E402
from lab_8 import api as lab8_api  # noqa: E402
from lab_8 import timeseries_db as tsdb  # noqa: E402

TELEMETRY_ROW_OPTIONS = ("10000", "30000", "50000", "100000")
DEFAULT_TELEMETRY_ROWS = 50000
FLASK_HOST = "127.0.0.1"
FLASK_PORT = 5050


def run_api_self_test(flask_app):
    """Прогоняет через Flask test_client чтение, SAVEPOINT, ROLLBACK TO, COMMIT и полный ROLLBACK."""
    client = flask_app.test_client()
    trace = []

    def step(method, url, payload=None):
        resp = client.open(url, method=method, json=payload)
        data = resp.get_json(silent=True)
        trace.append(f"{method} {url}  -->  HTTP {resp.status_code}")
        trace.append(json.dumps(data, ensure_ascii=False, indent=2))
        return resp.status_code, data

    step("GET", "/api/status")

    # Сценарий 1: транзакция SERIALIZABLE + 2 вставки + SAVEPOINT + ROLLBACK TO + COMMIT
    _, tx1 = step("POST", "/api/tx/begin", {"isolation": "SERIALIZABLE"})
    tx1_id = tx1["tx_id"]
    step("POST", f"/api/tx/{tx1_id}/insert", {"scooter_id": 1, "battery_pct": 91.5, "speed_kmh": 18.0})
    step("POST", f"/api/tx/{tx1_id}/savepoint", {"name": "sp_after_first"})
    step("POST", f"/api/tx/{tx1_id}/insert", {"scooter_id": 1, "battery_pct": 44.0, "speed_kmh": 24.5})
    step("GET", f"/api/telemetry?scooter_id=1&limit=3&tx_id={tx1_id}")
    step("POST", f"/api/tx/{tx1_id}/rollback_to", {"name": "sp_after_first"})
    step("POST", f"/api/tx/{tx1_id}/commit")

    # Сценарий 2: транзакция + вставка + полный ROLLBACK
    _, tx2 = step("POST", "/api/tx/begin", {"isolation": "READ COMMITTED"})
    tx2_id = tx2["tx_id"]
    step("POST", f"/api/tx/{tx2_id}/insert", {"scooter_id": 2, "battery_pct": 15.0, "speed_kmh": 5.0})
    step("POST", f"/api/tx/{tx2_id}/rollback")

    step("GET", "/api/telemetry?limit=3")
    step("GET", "/api/aggregates?limit=3")
    return "\n".join(trace)


def attach_timescale_tab(root, connection, browser_ctx, engine):
    """Добавляет 4-ю вкладку ЛР №8 (TimescaleDB / временные ряды, агрегаты и Flask REST API)."""
    notebook = browser_ctx["notebook"]
    append_log = browser_ctx["append_log"]
    reload_tables = browser_ctx["reload_tables"]
    shared_state = browser_ctx["state"]

    root.title(
        "Аренда самокатов — ЛР №4 + №5 + №6 + №7 + №8 (CRUD, транзакции, BLOB, Partitioning, TimescaleDB + Flask)"
    )

    tab_ts = ttk.Frame(notebook, padding=8)
    notebook.add(tab_ts, text="4. Временные ряды TimescaleDB и Flask API (ЛР №8)")
    tab_ts.columnconfigure(0, weight=3)
    tab_ts.columnconfigure(1, weight=2)
    tab_ts.rowconfigure(3, weight=1)
    tab_ts.rowconfigure(4, weight=1)

    ts_state = {
        "engine": engine,
        "last_results": [],
        "flask_app": lab8_api.create_app(engine_override=engine),
        "httpd": None,
        "thread": None,
    }

    def guard_no_open_tx():
        if shared_state.get("tx_cursor") is not None:
            messagebox.showwarning(
                "Открыта ручная транзакция",
                "Сначала завершите (COMMIT или ROLLBACK) открытую ручную транзакцию в верхней панели ЛР №5.",
                parent=root,
            )
            return False
        return True

    # --- Строка 0: статус движка ---
    engine_label = (
        "Движок: TimescaleDB (hypertable + time_bucket + Continuous Aggregate)"
        if engine == "timescaledb"
        else "Движок: PostgreSQL fallback (TimescaleDB не установлен в Postgres.app — суточные чанки + date_bin + MV)"
    )
    ttk.Label(tab_ts, text=engine_label).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))

    # --- Строка 1: генерация телеметрии, бенчмарк Chunk Pruning и обновление агрегатов ---
    row_gen = ttk.Frame(tab_ts)
    row_gen.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 6))

    ttk.Label(row_gen, text="Строк телеметрии:").grid(row=0, column=0, padx=(0, 4))
    rows_var = tk.StringVar(value=str(DEFAULT_TELEMETRY_ROWS))
    ttk.Combobox(row_gen, textvariable=rows_var, values=TELEMETRY_ROW_OPTIONS, width=8).grid(row=0, column=1, padx=(0, 6))
    gen_btn = ttk.Button(row_gen, text="1. Сгенерировать телеметрию")
    gen_btn.grid(row=0, column=2, padx=(0, 12))

    ttk.Label(row_gen, text="Окно (ч):").grid(row=0, column=3, padx=(0, 4))
    hours_var = tk.StringVar(value="1")
    ttk.Entry(row_gen, textvariable=hours_var, width=5).grid(row=0, column=4, padx=(0, 6))
    bench_btn = ttk.Button(row_gen, text="2. Сравнить EXPLAIN (Pruning + CAGG)")
    refresh_agg_btn = ttk.Button(row_gen, text="Обновить агрегаты")
    refresh_view_btn = ttk.Button(row_gen, text="Обновить списки")
    bench_btn.grid(row=0, column=5, padx=(0, 6))
    refresh_agg_btn.grid(row=0, column=6, padx=(0, 6))
    refresh_view_btn.grid(row=0, column=7)

    # --- Строка 2: управление Flask REST API ---
    row_api = ttk.Frame(tab_ts)
    row_api.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 8))

    api_status_var = tk.StringVar(value=f"Flask REST API: остановлен (http://{FLASK_HOST}:{FLASK_PORT})")
    api_start_btn = ttk.Button(row_api, text=f"Запустить Flask API (:{FLASK_PORT})")
    api_stop_btn = ttk.Button(row_api, text="Остановить Flask", state="disabled")
    api_test_btn = ttk.Button(row_api, text="Тест REST API (GET + COMMIT / SAVEPOINT / ROLLBACK)")
    api_start_btn.grid(row=0, column=0, padx=(0, 4))
    api_stop_btn.grid(row=0, column=1, padx=(0, 8))
    api_test_btn.grid(row=0, column=2, padx=(0, 10))
    ttk.Label(row_api, textvariable=api_status_var).grid(row=0, column=3, sticky="w")

    # --- Строка 3: слева чанки + почасовые агрегаты, справа график ускорения ---
    left_nb = ttk.Notebook(tab_ts)
    left_nb.grid(row=3, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))

    # Подвкладка А: чанки
    chunks_tab = ttk.Frame(left_nb, padding=4)
    chunks_tab.columnconfigure(0, weight=1)
    chunks_tab.rowconfigure(0, weight=1)
    left_nb.add(chunks_tab, text="Временные чанки (Chunks)")

    chunk_tree = ttk.Treeview(chunks_tab, columns=("name", "bounds", "rows", "size"), show="headings", height=6)
    for cid, title, width in (
        ("name", "Чанк", 165),
        ("bounds", "Временной интервал", 230),
        ("rows", "Строк", 70),
        ("size", "Размер", 75),
    ):
        chunk_tree.heading(cid, text=title)
        chunk_tree.column(cid, width=width, minwidth=55, anchor="w")
    c_y = ttk.Scrollbar(chunks_tab, orient="vertical", command=chunk_tree.yview)
    chunk_tree.configure(yscrollcommand=c_y.set)
    chunk_tree.grid(row=0, column=0, sticky="nsew")
    c_y.grid(row=0, column=1, sticky="ns")

    counts_var = tk.StringVar(value="Строк: regular = 0 | hypertable = 0")
    ttk.Label(chunks_tab, textvariable=counts_var).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

    # Подвкладка Б: почасовые агрегаты (Continuous Aggregate / Materialized View)
    agg_tab = ttk.Frame(left_nb, padding=4)
    agg_tab.columnconfigure(0, weight=1)
    agg_tab.rowconfigure(0, weight=1)
    left_nb.add(agg_tab, text="Почасовые агрегаты (CAGG / MV)")

    agg_tree = ttk.Treeview(
        agg_tab, columns=("bucket", "scooter", "bat", "spd", "cnt"), show="headings", height=6
    )
    for cid, title, width in (
        ("bucket", "Интервал (1 час UTC)", 150),
        ("scooter", "Самокат", 75),
        ("bat", "Ср. заряд %", 90),
        ("spd", "Ср. скор. км/ч", 105),
        ("cnt", "Замеров", 75),
    ):
        agg_tree.heading(cid, text=title)
        agg_tree.column(cid, width=width, minwidth=55, anchor="w")
    a_y = ttk.Scrollbar(agg_tab, orient="vertical", command=agg_tree.yview)
    agg_tree.configure(yscrollcommand=a_y.set)
    agg_tree.grid(row=0, column=0, sticky="nsew")
    a_y.grid(row=0, column=1, sticky="ns")

    chart_wrap = ttk.LabelFrame(tab_ts, text="График ускорения (Chunk Pruning + Агрегат)", padding=6)
    chart_wrap.grid(row=3, column=1, sticky="nsew", pady=(0, 8))
    chart_wrap.columnconfigure(0, weight=1)
    chart_wrap.rowconfigure(0, weight=1)

    chart_canvas = tk.Canvas(chart_wrap, bg="#ffffff", height=215, highlightthickness=1, highlightbackground="#cccccc")
    chart_canvas.grid(row=0, column=0, sticky="nsew")

    # --- Строка 4: вывод EXPLAIN ANALYZE и ответов Flask REST API ---
    out_wrap = ttk.LabelFrame(tab_ts, text="Планы EXPLAIN (ANALYZE, BUFFERS) и JSON-ответы Flask REST API", padding=6)
    out_wrap.grid(row=4, column=0, columnspan=2, sticky="nsew")
    out_wrap.columnconfigure(0, weight=1)
    out_wrap.rowconfigure(0, weight=1)

    out_text = tk.Text(out_wrap, wrap="none", height=9, state="disabled", font=("Menlo", 10))
    o_y = ttk.Scrollbar(out_wrap, orient="vertical", command=out_text.yview)
    o_x = ttk.Scrollbar(out_wrap, orient="horizontal", command=out_text.xview)
    out_text.configure(yscrollcommand=o_y.set, xscrollcommand=o_x.set)
    out_text.grid(row=0, column=0, sticky="nsew")
    o_y.grid(row=0, column=1, sticky="ns")
    o_x.grid(row=1, column=0, sticky="ew")

    def set_output(text):
        out_text.configure(state="normal")
        out_text.delete("1.0", tk.END)
        out_text.insert(tk.END, text)
        out_text.configure(state="disabled")

    def refresh_views():
        try:
            chunks = tsdb.fetch_chunks_info(connection, ts_state["engine"])
            reg_cnt, hyp_cnt = tsdb.fetch_telemetry_counts(connection)
            aggs = tsdb.fetch_hourly_aggregates(connection, ts_state["engine"], limit=100)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка чтения телеметрии", str(error), parent=root)
            return

        chunk_tree.delete(*chunk_tree.get_children())
        for ch in chunks:
            chunk_tree.insert("", "end", values=(ch["name"], ch["bounds"], ch["rows"], ch["size"]))
        counts_var.set(f"Строк: regular = {reg_cnt} | hypertable = {hyp_cnt} | чанков: {len(chunks)}")

        agg_tree.delete(*agg_tree.get_children())
        for row in aggs:
            agg_tree.insert(
                "",
                "end",
                values=(row["bucket"], row["scooter_id"], row["avg_battery"], row["avg_speed"], row["samples"]),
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
            inserted, elapsed = tsdb.populate_telemetry(connection, ts_state["engine"], row_count=count)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка генерации", str(error), parent=root)
            return
        finally:
            root.configure(cursor="")

        msg = (
            f"[ЛР №8] Сгенерировано {inserted} записей телеметрии за 10 суток в обычную таблицу и "
            f"гипертаблицу за {elapsed:.2f} с (агрегаты обновлены)."
        )
        append_log(msg)
        set_output(msg + "\nТеперь нажмите «2. Сравнить EXPLAIN (Pruning + CAGG)» или протестируйте Flask REST API.")
        refresh_views()
        reload_tables()

    def on_benchmark():
        if not guard_no_open_tx():
            return
        try:
            hours = max(1, int(hours_var.get().strip()))
        except ValueError:
            messagebox.showerror("Проверь окно", "Укажите целое число часов (>= 1).", parent=root)
            return

        root.configure(cursor="watch")
        root.update_idletasks()
        try:
            results = tsdb.run_chunk_pruning_benchmark(connection, ts_state["engine"], hours=hours)
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка EXPLAIN", str(error), parent=root)
            return
        finally:
            root.configure(cursor="")

        ts_state["last_results"] = results
        lab7_app.draw_benchmark_chart(chart_canvas, results)

        lines = [f"Фильтр времени: WHERE time > NOW() - INTERVAL '{hours} hour'\n"]
        for r in results:
            lines.append(
                f"=== {r['label']} ===\n"
                f"Execution Time: {r['execution_ms']:.3f} мс (Planning: {r['planning_ms']:.3f} мс) | "
                f"Буферы (8 КБ): {r['buffers']} | Сканы: {', '.join(r['scan_types'])} | "
                f"Объекты: {', '.join(r['scanned_relations'])}\n"
                f"{r['plan_text']}\n"
            )
        set_output("\n".join(lines))
        append_log(
            f"[ЛР №8 EXPLAIN] regular={results[0]['execution_ms']:.2f} мс | "
            f"chunks={results[1]['execution_ms']:.2f} мс | "
            f"agg={results[2]['execution_ms']:.2f} мс."
        )

    def on_refresh_agg():
        if not guard_no_open_tx():
            return
        try:
            tsdb.refresh_aggregates(connection, ts_state["engine"])
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка обновления агрегатов", str(error), parent=root)
            return
        append_log(f"[ЛР №8] Обновлено представление {tsdb.aggregate_view_name(ts_state['engine'])}.")
        refresh_views()

    def on_api_start():
        if ts_state["httpd"] is not None:
            return
        try:
            httpd = make_server(FLASK_HOST, FLASK_PORT, ts_state["flask_app"], threaded=True)
        except OSError as error:
            messagebox.showerror("Ошибка запуска Flask", str(error), parent=root)
            return
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        ts_state["httpd"] = httpd
        ts_state["thread"] = thread
        api_start_btn.configure(state="disabled")
        api_stop_btn.configure(state="normal")
        api_status_var.set(f"Flask REST API: работает на http://{FLASK_HOST}:{FLASK_PORT}")
        append_log(f"[ЛР №8 Flask] Сервер запущен: http://{FLASK_HOST}:{FLASK_PORT}/api/status")

    def on_api_stop():
        httpd = ts_state["httpd"]
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
            ts_state["httpd"] = None
            ts_state["thread"] = None
        ts_state["flask_app"].tx_manager.close_all()
        api_start_btn.configure(state="normal")
        api_stop_btn.configure(state="disabled")
        api_status_var.set(f"Flask REST API: остановлен (http://{FLASK_HOST}:{FLASK_PORT})")
        append_log("[ЛР №8 Flask] Сервер остановлен.")

    def on_api_test():
        if not guard_no_open_tx():
            return
        try:
            report = run_api_self_test(ts_state["flask_app"])
        except Exception as error:
            messagebox.showerror("Ошибка теста API", str(error), parent=root)
            return
        set_output("=== Самопроверка Flask REST API (GET + BEGIN/SAVEPOINT/ROLLBACK TO/COMMIT + ROLLBACK) ===\n" + report)
        append_log("[ЛР №8 Flask] Пройден тест REST API: GET, SAVEPOINT, ROLLBACK TO, COMMIT, ROLLBACK.")
        refresh_views()

    prev_close = root.protocol("WM_DELETE_WINDOW")

    def on_close_all():
        on_api_stop()
        if callable(prev_close):
            prev_close()
        else:
            root.destroy()

    gen_btn.configure(command=on_generate)
    bench_btn.configure(command=on_benchmark)
    refresh_agg_btn.configure(command=on_refresh_agg)
    refresh_view_btn.configure(command=refresh_views)
    api_start_btn.configure(command=on_api_start)
    api_stop_btn.configure(command=on_api_stop)
    api_test_btn.configure(command=on_api_test)
    chart_canvas.bind("<Configure>", lambda _e: lab7_app.draw_benchmark_chart(chart_canvas, ts_state["last_results"]))
    root.protocol("WM_DELETE_WINDOW", on_close_all)

    notebook.select(tab_ts)
    refresh_views()
    lab7_app.draw_benchmark_chart(chart_canvas, [])
    return tab_ts


def main():
    root = tk.Tk()
    sql_dir = DATABASES_DIR / "sql"
    try:
        with closing(tsdb.connect_db()) as connection:
            with connection, connection.cursor() as cursor:
                cursor.execute("SELECT version()")
                print(cursor.fetchone()[0])
                cursor.execute((sql_dir / "tariffs.sql").read_text(encoding="utf-8"))
                cursor.execute((sql_dir / "scooter_files.sql").read_text(encoding="utf-8"))
                cursor.execute((sql_dir / "rides_partitioning.sql").read_text(encoding="utf-8"))
            engine = tsdb.init_telemetry_schema(connection)
            print("Time-series engine:", engine)
            browser_ctx = lab6_app.show_database_browser(root, connection)
            lab7_app.attach_partitioning_tab(root, connection, browser_ctx)
            attach_timescale_tab(root, connection, browser_ctx, engine)
            root.mainloop()
    except psycopg2.Error as error:
        messagebox.showerror("PostgreSQL", str(error), parent=root)
        root.destroy()


if __name__ == "__main__":
    main()
