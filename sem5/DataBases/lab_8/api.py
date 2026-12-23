import sys
from contextlib import closing
from pathlib import Path

import psycopg2
from flask import Flask, jsonify, request

DATABASES_DIR = Path(__file__).resolve().parents[1]
if str(DATABASES_DIR) not in sys.path:
    sys.path.insert(0, str(DATABASES_DIR))

from lab_8 import timeseries_db as tsdb  # noqa: E402


def create_app(conn_factory=tsdb.connect_db, engine_override=None):
    """Создаёт Flask REST API для чтения временных рядов и управления транзакциями (COMMIT/ROLLBACK/SAVEPOINT)."""
    flask_app = Flask(__name__)
    flask_app.json.ensure_ascii = False
    tx_manager = tsdb.TransactionManager(conn_factory=conn_factory)
    state = {"engine": engine_override}

    def get_engine(conn):
        if state["engine"] is None:
            state["engine"] = tsdb.init_telemetry_schema(conn)
        return state["engine"]

    @flask_app.errorhandler(KeyError)
    def handle_not_found(err):
        return jsonify({"error": str(err).strip("'")}), 404

    @flask_app.errorhandler(ValueError)
    def handle_bad_request(err):
        return jsonify({"error": str(err)}), 400

    @flask_app.errorhandler(psycopg2.Error)
    def handle_db_error(err):
        return jsonify({"error": str(err).strip()}), 400

    @flask_app.get("/")
    def index():
        return (
            "<h2>ЛР №8 — REST API временных рядов (scooter_labs / TimescaleDB)</h2>"
            "<ul>"
            "<li><code>GET /api/status</code> — состояние БД, движок (TimescaleDB/fallback), число строк</li>"
            "<li><code>GET /api/telemetry?scooter_id=1&amp;hours=24&amp;limit=20&amp;tx_id=...</code> — чтение телеметрии</li>"
            "<li><code>GET /api/aggregates?scooter_id=1&amp;limit=20</code> — почасовые агрегаты (Continuous Aggregate / MV)</li>"
            "<li><code>GET /api/chunks</code> — список временных чанков</li>"
            "<li><code>POST /api/populate</code> — генерация телеметрии (JSON: <code>{\"rows\": 20000}</code>)</li>"
            "<li><code>POST /api/benchmark</code> — сравнение EXPLAIN ANALYZE (JSON: <code>{\"hours\": 1}</code>)</li>"
            "<li><code>POST /api/tx/begin</code> — старт транзакции (JSON: <code>{\"isolation\": \"SERIALIZABLE\"}</code>)</li>"
            "<li><code>POST /api/tx/&lt;tx_id&gt;/insert</code> — вставка записи в транзакцию</li>"
            "<li><code>POST /api/tx/&lt;tx_id&gt;/savepoint</code> — создать SAVEPOINT</li>"
            "<li><code>POST /api/tx/&lt;tx_id&gt;/rollback_to</code> — ROLLBACK TO SAVEPOINT</li>"
            "<li><code>POST /api/tx/&lt;tx_id&gt;/commit</code> — зафиксировать транзакцию (COMMIT)</li>"
            "<li><code>POST /api/tx/&lt;tx_id&gt;/rollback</code> — откатить транзакцию (ROLLBACK)</li>"
            "</ul>"
        )

    @flask_app.get("/api/status")
    def api_status():
        with closing(conn_factory()) as conn:
            engine = get_engine(conn)
            reg_cnt, hyp_cnt = tsdb.fetch_telemetry_counts(conn)
            chunks = tsdb.fetch_chunks_info(conn, engine)
            with conn, conn.cursor() as cur:
                cur.execute("SELECT version()")
                pg_version = cur.fetchone()[0]
        return jsonify(
            {
                "postgres": pg_version,
                "engine": engine,
                "regular_rows": reg_cnt,
                "hypertable_rows": hyp_cnt,
                "chunks_count": len(chunks),
                "active_transactions": tx_manager.list_active(),
            }
        )

    @flask_app.get("/api/telemetry")
    def api_telemetry():
        scooter_id = request.args.get("scooter_id", type=int)
        hours = request.args.get("hours", default=24, type=int)
        limit = min(500, max(1, request.args.get("limit", default=50, type=int)))
        tx_id = request.args.get("tx_id")

        if tx_id:
            rows = tx_manager.read_telemetry(tx_id, scooter_id=scooter_id, hours=hours, limit=limit)
            return jsonify({"scope": f"transaction:{tx_id}", "count": len(rows), "items": rows})

        with closing(conn_factory()) as conn:
            get_engine(conn)
            rows = tsdb.fetch_recent_telemetry(conn, scooter_id=scooter_id, hours=hours, limit=limit)
        return jsonify({"scope": "committed", "count": len(rows), "items": rows})

    @flask_app.get("/api/aggregates")
    def api_aggregates():
        scooter_id = request.args.get("scooter_id", type=int)
        limit = min(500, max(1, request.args.get("limit", default=50, type=int)))
        with closing(conn_factory()) as conn:
            engine = get_engine(conn)
            rows = tsdb.fetch_hourly_aggregates(conn, engine, scooter_id=scooter_id, limit=limit)
        return jsonify({"view": tsdb.aggregate_view_name(engine), "count": len(rows), "items": rows})

    @flask_app.get("/api/chunks")
    def api_chunks():
        with closing(conn_factory()) as conn:
            engine = get_engine(conn)
            chunks = tsdb.fetch_chunks_info(conn, engine)
        return jsonify({"engine": engine, "count": len(chunks), "chunks": chunks})

    @flask_app.post("/api/populate")
    def api_populate():
        payload = request.get_json(silent=True) or {}
        rows = int(payload.get("rows", 20000))
        hours_back = int(payload.get("hours_back", 240))
        if rows <= 0 or rows > 500000:
            raise ValueError("Параметр rows должен быть в диапазоне 1..500000.")
        with closing(conn_factory()) as conn:
            engine = get_engine(conn)
            inserted, elapsed = tsdb.populate_telemetry(conn, engine, row_count=rows, hours_back=hours_back)
        return jsonify({"inserted": inserted, "elapsed_sec": round(elapsed, 3), "engine": engine})

    @flask_app.post("/api/benchmark")
    def api_benchmark():
        payload = request.get_json(silent=True) or {}
        hours = max(1, int(payload.get("hours", 1)))
        with closing(conn_factory()) as conn:
            engine = get_engine(conn)
            results = tsdb.run_chunk_pruning_benchmark(conn, engine, hours=hours)
        return jsonify({"hours": hours, "engine": engine, "results": results})

    # --- Маршруты управления транзакциями: BEGIN, INSERT, SAVEPOINT, ROLLBACK TO, COMMIT, ROLLBACK ---

    @flask_app.post("/api/tx/begin")
    def api_tx_begin():
        payload = request.get_json(silent=True) or {}
        isolation = payload.get("isolation", "READ COMMITTED")
        return jsonify(tx_manager.begin(isolation)), 201

    @flask_app.post("/api/tx/<tx_id>/insert")
    def api_tx_insert(tx_id):
        payload = request.get_json(silent=True) or {}
        for field in ("scooter_id", "battery_pct", "speed_kmh"):
            if field not in payload:
                raise ValueError(f"Отсутствует обязательное поле '{field}'.")
        res = tx_manager.insert_telemetry(
            tx_id,
            scooter_id=payload["scooter_id"],
            battery_pct=payload["battery_pct"],
            speed_kmh=payload["speed_kmh"],
            ts=payload.get("time"),
        )
        return jsonify(res), 201

    @flask_app.post("/api/tx/<tx_id>/savepoint")
    def api_tx_savepoint(tx_id):
        payload = request.get_json(silent=True) or {}
        return jsonify(tx_manager.add_savepoint(tx_id, name=payload.get("name"))), 201

    @flask_app.post("/api/tx/<tx_id>/rollback_to")
    def api_tx_rollback_to(tx_id):
        payload = request.get_json(silent=True) or {}
        if not payload.get("name"):
            raise ValueError("Укажите поле 'name' с именем точки сохранения.")
        return jsonify(tx_manager.rollback_to_savepoint(tx_id, payload["name"]))

    @flask_app.post("/api/tx/<tx_id>/commit")
    def api_tx_commit(tx_id):
        return jsonify(tx_manager.finish(tx_id, commit=True))

    @flask_app.post("/api/tx/<tx_id>/rollback")
    def api_tx_rollback(tx_id):
        return jsonify(tx_manager.finish(tx_id, commit=False))

    flask_app.tx_manager = tx_manager
    return flask_app


if __name__ == "__main__":
    app = create_app()
    print("Flask REST API (ЛР №8) запущен на http://127.0.0.1:5050")
    app.run(host="127.0.0.1", port=5050, debug=False, use_reloader=False)
