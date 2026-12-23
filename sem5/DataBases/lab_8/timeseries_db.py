import os
import random
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import psycopg2
from psycopg2 import extensions, extras, sql

ISOLATION_LEVELS = {
    "READ COMMITTED": extensions.ISOLATION_LEVEL_READ_COMMITTED,
    "REPEATABLE READ": extensions.ISOLATION_LEVEL_REPEATABLE_READ,
    "SERIALIZABLE": extensions.ISOLATION_LEVEL_SERIALIZABLE,
}

SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,50}$")


def connect_db():
    """Открывает соединение с PostgreSQL (по умолчанию база scooter_labs)."""
    return psycopg2.connect(dbname=os.getenv("PGDATABASE", "scooter_labs"))


def detect_timescaledb(connection):
    """Проверяет в pg_available_extensions, установлено ли C-расширение timescaledb на сервере."""
    with connection, connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb'")
        return cursor.fetchone() is not None


def ensure_fallback_daily_chunks(connection, start_dt, end_dt):
    """В fallback-режиме (без C-расширения TimescaleDB) создаёт суточные RANGE-чанки по полю time."""
    day = start_dt.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    last_day = end_dt.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    with connection, connection.cursor() as cursor:
        while day <= last_day:
            next_day = day + timedelta(days=1)
            chunk_name = f"scooter_telemetry_{day.strftime('%Y%m%d')}"
            cursor.execute(
                sql.SQL(
                    "CREATE TABLE IF NOT EXISTS {} PARTITION OF scooter_telemetry "
                    "FOR VALUES FROM (%s) TO (%s)"
                ).format(sql.Identifier(chunk_name)),
                (day, next_day),
            )
            day = next_day


def init_telemetry_schema(connection):
    """Инициализирует таблицы временных рядов: реальный TimescaleDB или совместимый PostgreSQL-режим."""
    has_timescale = detect_timescaledb(connection)

    with connection, connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS scooter_telemetry_regular (
                time timestamptz NOT NULL,
                scooter_id integer NOT NULL,
                battery_pct double precision NOT NULL CHECK (battery_pct >= 0 AND battery_pct <= 100),
                speed_kmh double precision NOT NULL CHECK (speed_kmh >= 0)
            )
            """
        )

    if has_timescale:
        with connection, connection.cursor() as cursor:
            cursor.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS scooter_telemetry (
                    time timestamptz NOT NULL,
                    scooter_id integer NOT NULL,
                    battery_pct double precision NOT NULL CHECK (battery_pct >= 0 AND battery_pct <= 100),
                    speed_kmh double precision NOT NULL CHECK (speed_kmh >= 0)
                )
                """
            )
            cursor.execute(
                "SELECT create_hypertable('scooter_telemetry', 'time', "
                "if_not_exists => TRUE, chunk_time_interval => INTERVAL '1 day')"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_scooter_telemetry_scooter_time "
                "ON scooter_telemetry (scooter_id, time DESC)"
            )
            cursor.execute(
                """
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
                WITH NO DATA
                """
            )
        return "timescaledb"

    # Совместимый режим (например, для macOS Postgres.app без C-расширения TimescaleDB)
    with connection, connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS scooter_telemetry (
                time timestamptz NOT NULL,
                scooter_id integer NOT NULL,
                battery_pct double precision NOT NULL CHECK (battery_pct >= 0 AND battery_pct <= 100),
                speed_kmh double precision NOT NULL CHECK (speed_kmh >= 0)
            ) PARTITION BY RANGE (time)
            """
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_scooter_telemetry_time "
            "ON scooter_telemetry (time DESC)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_scooter_telemetry_scooter_time "
            "ON scooter_telemetry (scooter_id, time DESC)"
        )
        cursor.execute(
            """
            CREATE MATERIALIZED VIEW IF NOT EXISTS telemetry_hourly_mv AS
            SELECT
                date_bin('1 hour', time, timestamptz '2025-01-01 00:00:00+00') AS bucket,
                scooter_id,
                round(avg(battery_pct)::numeric, 2) AS avg_battery,
                round(avg(speed_kmh)::numeric, 2) AS avg_speed,
                count(*) AS samples
            FROM scooter_telemetry
            GROUP BY bucket, scooter_id
            """
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_telemetry_hourly_mv_bucket "
            "ON telemetry_hourly_mv (bucket DESC, scooter_id)"
        )

    now_utc = datetime.now(timezone.utc)
    ensure_fallback_daily_chunks(connection, now_utc - timedelta(days=12), now_utc + timedelta(days=2))
    return "postgres_fallback"


def aggregate_view_name(engine):
    return "telemetry_hourly_cagg" if engine == "timescaledb" else "telemetry_hourly_mv"


def refresh_aggregates(connection, engine):
    """Обновляет непрерывный агрегат TimescaleDB или материализованное представление PostgreSQL."""
    if engine == "timescaledb":
        # CALL refresh_continuous_aggregate нельзя выполнять внутри открытой транзакции
        connection.rollback()
        connection.set_isolation_level(extensions.ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with connection.cursor() as cursor:
                cursor.execute("CALL refresh_continuous_aggregate('telemetry_hourly_cagg', NULL, NULL)")
        finally:
            connection.set_isolation_level(extensions.ISOLATION_LEVEL_READ_COMMITTED)
    else:
        with connection, connection.cursor() as cursor:
            cursor.execute("REFRESH MATERIALIZED VIEW telemetry_hourly_mv")


# =====================================================================
# Генерация телеметрии и анализ Chunk Pruning (Этапы 4 и 5)
# =====================================================================


def generate_telemetry_rows(row_count=50000, hours_back=240, seed=42):
    """Генерирует телеметрию самокатов (время, ID самоката, заряд %, скорость км/ч) за последние hours_back часов."""
    rng = random.Random(seed)
    now_utc = datetime.now(timezone.utc)
    total_seconds = max(3600, int(hours_back * 3600))
    step_sec = total_seconds / max(1, row_count)
    start_dt = now_utc - timedelta(seconds=total_seconds)

    for idx in range(row_count):
        ts = start_dt + timedelta(seconds=idx * step_sec)
        scooter_id = rng.randint(1, 50)
        battery_pct = round(rng.uniform(12.0, 100.0), 1)
        speed_kmh = round(rng.uniform(0.0, 25.0), 1)
        yield (ts, scooter_id, battery_pct, speed_kmh)


def populate_telemetry(connection, engine, row_count=50000, hours_back=240, batch_size=5000):
    """Наполняет одинаковыми временными рядами обычную таблицу и гипертаблицу/чанки + обновляет агрегаты."""
    t0 = time.perf_counter()
    now_utc = datetime.now(timezone.utc)
    if engine != "timescaledb":
        ensure_fallback_daily_chunks(
            connection,
            now_utc - timedelta(hours=hours_back + 24),
            now_utc + timedelta(days=2),
        )

    with connection, connection.cursor() as cursor:
        cursor.execute("TRUNCATE TABLE scooter_telemetry_regular, scooter_telemetry")
        reg_sql = (
            "INSERT INTO scooter_telemetry_regular (time, scooter_id, battery_pct, speed_kmh) VALUES %s"
        )
        hyp_sql = "INSERT INTO scooter_telemetry (time, scooter_id, battery_pct, speed_kmh) VALUES %s"

        batch = []
        for rec in generate_telemetry_rows(row_count=row_count, hours_back=hours_back):
            batch.append(rec)
            if len(batch) >= batch_size:
                extras.execute_values(cursor, reg_sql, batch, page_size=batch_size)
                extras.execute_values(cursor, hyp_sql, batch, page_size=batch_size)
                batch.clear()
        if batch:
            extras.execute_values(cursor, reg_sql, batch, page_size=len(batch))
            extras.execute_values(cursor, hyp_sql, batch, page_size=len(batch))

        cursor.execute("ANALYZE scooter_telemetry_regular")
        cursor.execute("ANALYZE scooter_telemetry")

    refresh_aggregates(connection, engine)
    return row_count, time.perf_counter() - t0


def fetch_chunks_info(connection, engine):
    """Возвращает список временных сегментов (чанков) с интервалами времени, числом строк и размером."""
    with connection, connection.cursor() as cursor:
        if engine == "timescaledb":
            cursor.execute(
                """
                SELECT
                    chunk_name,
                    chunk_schema,
                    to_char(range_start, 'YYYY-MM-DD HH24:MI') || ' .. ' ||
                    to_char(range_end, 'YYYY-MM-DD HH24:MI') AS bounds,
                    pg_size_pretty(pg_total_relation_size(format('%I.%I', chunk_schema, chunk_name)))
                FROM timescaledb_information.chunks
                WHERE hypertable_name = 'scooter_telemetry'
                ORDER BY range_start DESC
                """
            )
            raw = cursor.fetchall()
            out = []
            for chunk_name, chunk_schema, bounds, size_str in raw:
                cursor.execute(
                    sql.SQL("SELECT count(*) FROM {}.{}").format(
                        sql.Identifier(chunk_schema), sql.Identifier(chunk_name)
                    )
                )
                out.append({"name": chunk_name, "bounds": bounds, "rows": cursor.fetchone()[0], "size": size_str})
            return out

        cursor.execute(
            """
            SELECT
                c.relname AS chunk_name,
                pg_get_expr(c.relpartbound, c.oid) AS bounds,
                pg_size_pretty(pg_total_relation_size(c.oid)) AS chunk_size
            FROM pg_inherits i
            JOIN pg_class c ON c.oid = i.inhrelid
            JOIN pg_class p ON p.oid = i.inhparent
            WHERE p.relname = 'scooter_telemetry'
            ORDER BY c.relname DESC
            """
        )
        raw = cursor.fetchall()
        out = []
        for chunk_name, bounds, size_str in raw:
            cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(chunk_name)))
            out.append({"name": chunk_name, "bounds": bounds, "rows": cursor.fetchone()[0], "size": size_str})
        return out


def fetch_telemetry_counts(connection):
    with connection, connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM scooter_telemetry_regular")
        reg_cnt = cursor.fetchone()[0]
        cursor.execute("SELECT count(*) FROM scooter_telemetry")
        hyp_cnt = cursor.fetchone()[0]
    return reg_cnt, hyp_cnt


def _walk_plan(node, relations, scans):
    rel = node.get("Relation Name")
    ntype = node.get("Node Type", "")
    if rel and rel not in relations:
        relations.append(rel)
    if "Scan" in ntype and ntype not in scans:
        scans.append(ntype)
    buffers = node.get("Shared Hit Blocks", 0) + node.get("Shared Read Blocks", 0)
    for child in node.get("Plans", []):
        _walk_plan(child, relations, scans)
    return buffers


def _explain_query(connection, query_sql, params, label):
    json_sql = sql.SQL("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ") + query_sql
    text_sql = sql.SQL("EXPLAIN (ANALYZE, BUFFERS) ") + query_sql

    with connection, connection.cursor() as cursor:
        cursor.execute(json_sql, params)
        doc = cursor.fetchone()[0][0]
        cursor.execute(text_sql, params)
        plan_text = "\n".join(row[0] for row in cursor.fetchall())

    root_node = doc["Plan"]
    relations, scans = [], []
    buffers = _walk_plan(root_node, relations, scans)
    return {
        "label": label,
        "execution_ms": float(doc.get("Execution Time", 0.0)),
        "planning_ms": float(doc.get("Planning Time", 0.0)),
        "actual_rows": int(root_node.get("Actual Rows", 0)),
        "buffers": int(buffers),
        "scanned_relations": relations,
        "scan_types": scans,
        "plan_text": plan_text,
    }


def run_chunk_pruning_benchmark(connection, engine, hours=1):
    """Этапы 5 и 6: сравнивает обычную таблицу, гипертаблицу (Chunk Pruning) и непрерывный агрегат/MV."""
    q_reg = sql.SQL(
        "SELECT avg(battery_pct), avg(speed_kmh), count(*) "
        "FROM scooter_telemetry_regular WHERE time > NOW() - (%s * INTERVAL '1 hour')"
    )
    q_hyp = sql.SQL(
        "SELECT avg(battery_pct), avg(speed_kmh), count(*) "
        "FROM scooter_telemetry WHERE time > NOW() - (%s * INTERVAL '1 hour')"
    )
    view_id = sql.Identifier(aggregate_view_name(engine))
    q_agg = sql.SQL(
        "SELECT avg(avg_battery), avg(avg_speed), sum(samples) "
        "FROM {} WHERE bucket > NOW() - (%s * INTERVAL '1 hour')"
    ).format(view_id)

    m_reg = _explain_query(connection, q_reg, (hours,), "1. Обычная таблица (regular)")
    m_hyp = _explain_query(connection, q_hyp, (hours,), "2. Гипертаблица / Чанки (Pruning)")
    m_agg = _explain_query(connection, q_agg, (hours,), f"3. Агрегат ({aggregate_view_name(engine)})")
    return [m_reg, m_hyp, m_agg]


def fetch_recent_telemetry(connection, scooter_id=None, hours=24, limit=50, tx_cursor=None):
    """Читает последние записи телеметрии (поддерживает чтение внутри открытой транзакции tx_cursor)."""
    where_parts = ["time > NOW() - (%s * INTERVAL '1 hour')"]
    params = [hours]
    if scooter_id is not None:
        where_parts.append("scooter_id = %s")
        params.append(scooter_id)
    params.append(limit)
    query = (
        "SELECT to_char(time AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), "
        "scooter_id, battery_pct, speed_kmh "
        f"FROM scooter_telemetry WHERE {' AND '.join(where_parts)} "
        "ORDER BY time DESC LIMIT %s"
    )

    if tx_cursor is not None:
        tx_cursor.execute(query, params)
        rows = tx_cursor.fetchall()
    else:
        with connection, connection.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()

    return [
        {"time": r[0], "scooter_id": r[1], "battery_pct": r[2], "speed_kmh": r[3]}
        for r in rows
    ]


def fetch_hourly_aggregates(connection, engine, scooter_id=None, limit=50):
    """Читает почасовые агрегаты из Continuous Aggregate / Materialized View."""
    view_id = sql.Identifier(aggregate_view_name(engine))
    if scooter_id is not None:
        query = sql.SQL(
            "SELECT to_char(bucket AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI'), "
            "scooter_id, avg_battery, avg_speed, samples "
            "FROM {} WHERE scooter_id = %s ORDER BY bucket DESC LIMIT %s"
        ).format(view_id)
        params = (scooter_id, limit)
    else:
        query = sql.SQL(
            "SELECT to_char(bucket AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI'), "
            "scooter_id, avg_battery, avg_speed, samples "
            "FROM {} ORDER BY bucket DESC, scooter_id ASC LIMIT %s"
        ).format(view_id)
        params = (limit,)

    with connection, connection.cursor() as cursor:
        cursor.execute(query, params)
        rows = cursor.fetchall()

    return [
        {
            "bucket": r[0],
            "scooter_id": r[1],
            "avg_battery": float(r[2]),
            "avg_speed": float(r[3]),
            "samples": int(r[4]),
        }
        for r in rows
    ]


# =====================================================================
# Менеджер транзакций для Flask REST API (COMMIT / ROLLBACK / SAVEPOINT)
# =====================================================================


class TransactionManager:
    """Управляет открытыми транзакциями PostgreSQL для REST API (COMMIT, ROLLBACK, SAVEPOINT)."""

    def __init__(self, conn_factory=connect_db):
        self._conn_factory = conn_factory
        self._lock = threading.Lock()
        self._sessions = {}

    def list_active(self):
        with self._lock:
            return [
                {"tx_id": tx_id, "isolation": s["isolation"], "savepoints": list(s["savepoints"])}
                for tx_id, s in self._sessions.items()
            ]

    def begin(self, isolation_name="READ COMMITTED"):
        iso_key = isolation_name.upper().strip()
        if iso_key not in ISOLATION_LEVELS:
            raise ValueError(f"Неизвестный уровень изоляции. Доступны: {', '.join(ISOLATION_LEVELS)}")

        conn = self._conn_factory()
        conn.set_isolation_level(ISOLATION_LEVELS[iso_key])
        cursor = conn.cursor()
        try:
            cursor.execute("SHOW transaction_isolation")
            actual_iso = cursor.fetchone()[0]
            cursor.execute("SAVEPOINT sp_0")
        except Exception:
            cursor.close()
            conn.close()
            raise

        tx_id = uuid.uuid4().hex[:10]
        with self._lock:
            self._sessions[tx_id] = {
                "conn": conn,
                "cursor": cursor,
                "isolation": actual_iso,
                "savepoints": ["sp_0"],
                "counter": 0,
            }
        return {"tx_id": tx_id, "isolation": actual_iso, "savepoints": ["sp_0"]}

    def _get_session(self, tx_id):
        session = self._sessions.get(tx_id)
        if session is None:
            raise KeyError(f"Транзакция '{tx_id}' не найдена или уже завершена.")
        return session

    def insert_telemetry(self, tx_id, scooter_id, battery_pct, speed_kmh, ts=None):
        ts_val = ts or datetime.now(timezone.utc)
        with self._lock:
            session = self._get_session(tx_id)
            cursor = session["cursor"]
            cursor.execute("SAVEPOINT _api_guard")
            try:
                cursor.execute(
                    "INSERT INTO scooter_telemetry (time, scooter_id, battery_pct, speed_kmh) "
                    "VALUES (%s, %s, %s, %s)",
                    (ts_val, int(scooter_id), float(battery_pct), float(speed_kmh)),
                )
            except Exception:
                cursor.execute("ROLLBACK TO SAVEPOINT _api_guard")
                cursor.execute("RELEASE SAVEPOINT _api_guard")
                raise
            cursor.execute("RELEASE SAVEPOINT _api_guard")
        return {
            "tx_id": tx_id,
            "inserted": {
                "time": ts_val.isoformat() if isinstance(ts_val, datetime) else str(ts_val),
                "scooter_id": int(scooter_id),
                "battery_pct": float(battery_pct),
                "speed_kmh": float(speed_kmh),
            },
        }

    def read_telemetry(self, tx_id, scooter_id=None, hours=24, limit=50):
        with self._lock:
            session = self._get_session(tx_id)
            return fetch_recent_telemetry(
                session["conn"],
                scooter_id=scooter_id,
                hours=hours,
                limit=limit,
                tx_cursor=session["cursor"],
            )

    def add_savepoint(self, tx_id, name=None):
        with self._lock:
            session = self._get_session(tx_id)
            if name:
                sp_name = name.strip().lower()
                if not SAFE_IDENT_RE.match(sp_name):
                    raise ValueError("Имя SAVEPOINT должно состоять из a-z, 0-9, _ и начинаться с буквы.")
            else:
                session["counter"] += 1
                sp_name = f"sp_{session['counter']}"
            session["cursor"].execute(sql.SQL("SAVEPOINT {}").format(sql.Identifier(sp_name)))
            if sp_name not in session["savepoints"]:
                session["savepoints"].append(sp_name)
            return {"tx_id": tx_id, "created": sp_name, "savepoints": list(session["savepoints"])}

    def rollback_to_savepoint(self, tx_id, name):
        with self._lock:
            session = self._get_session(tx_id)
            target = name.strip().lower()
            if target not in session["savepoints"]:
                raise ValueError(f"Точка '{target}' отсутствует в списке {session['savepoints']}.")
            session["cursor"].execute(sql.SQL("ROLLBACK TO SAVEPOINT {}").format(sql.Identifier(target)))
            idx = session["savepoints"].index(target)
            session["savepoints"] = session["savepoints"][: idx + 1]
            return {"tx_id": tx_id, "rolled_back_to": target, "savepoints": list(session["savepoints"])}

    def finish(self, tx_id, commit=True):
        with self._lock:
            session = self._sessions.pop(tx_id, None)
            if session is None:
                raise KeyError(f"Транзакция '{tx_id}' не найдена или уже завершена.")
            try:
                if commit:
                    session["conn"].commit()
                else:
                    session["conn"].rollback()
            finally:
                session["cursor"].close()
                session["conn"].close()
        return {"tx_id": tx_id, "status": "committed" if commit else "rolled_back"}

    def close_all(self):
        with self._lock:
            for session in self._sessions.values():
                try:
                    session["conn"].rollback()
                    session["cursor"].close()
                    session["conn"].close()
                except Exception:
                    pass
            self._sessions.clear()
