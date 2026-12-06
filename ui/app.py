"""Панель MMORPG по мотивам UI RealTime-AnalyticsPlatform преподавателя."""
from __future__ import annotations

import os
import time
from typing import Any

import clickhouse_connect
import httpx
import requests
from fastapi import FastAPI, Query
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="MMORPG Telemetry")

CH = {
    "host": os.environ.get("CLICKHOUSE_HOST", "clickhouse"),
    "port": int(os.environ.get("CLICKHOUSE_PORT", "8123")),
    "username": os.environ.get("CLICKHOUSE_USER", "default"),
    "password": os.environ.get("CLICKHOUSE_PASSWORD", "clickhouse"),
    "database": os.environ.get("CLICKHOUSE_DATABASE", "analytics"),
}
SUPERSET_URL = os.environ.get("SUPERSET_URL", "http://superset:8088").rstrip("/")
GENERATOR_CONTROL_URL = os.environ.get("GENERATOR_CONTROL_URL", "http://generator:9100").rstrip("/")

POLL_SECONDS = int(os.environ.get("UI_POLL_SECONDS", "3"))

# Каталог статики (index.html, style.css, app.js) рядом с этим файлом.
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_STATIC_DIR = os.path.join(_BASE_DIR, "static")

TABLES = ("fact_combat_events", "dim_players", "hourly_realm_activity")
PROJECT = os.environ.get("COMPOSE_PROJECT", "stream-analytics")

class BatchSize(BaseModel):
    batch_size: int = Field(strict=True, ge=1, le=10000)


app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


@app.get("/", response_class=FileResponse)
def index() -> str:
    return os.path.join(_STATIC_DIR, "index.html")


def _client() -> clickhouse_connect.driver.Client:
    """Прямой клиент ClickHouse (без привязки к конкретной БД в URL)."""
    return clickhouse_connect.get_client(**CH)


def _ch_query(sql: str, params: dict[str, Any] | None = None) -> list[list[Any]]:
    """Выполнить SQL в ClickHouse и вернуть строки. Кидает исключение при ошибке."""
    with _client() as client:
        result = client.query(sql, parameters=params)
    return result.result_rows


def check_clickhouse() -> dict[str, Any]:
    start = time.perf_counter()
    try:
        with _client() as client:
            pong = client.command("SELECT 1")
        return {"ok": True, "pong": pong == 1, "latency_ms": round((time.perf_counter() - start) * 1000, 1)}
    except Exception as exc:  # noqa: BLE001 — любой сбой сети наружу как статус
        return {"ok": False, "error": str(exc)}


def check_superset() -> dict[str, Any]:
    try:
        resp = requests.get(f"{SUPERSET_URL}/health", timeout=3)
        return {"ok": resp.status_code == 200, "http": resp.status_code}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def check_generator(running: bool) -> dict[str, Any]:
    """Сводка по событиям, игрокам и фазе генерации."""
    now = time.time()
    try:
        rows_total, max_ts, min_ts, players, anomalies = _ch_query("""
            SELECT count(), maxOrNull(timestamp), minOrNull(timestamp),
                   uniqExact(player_id), countIf(is_anomaly)
            FROM fact_combat_events
        """)[0]

        # Фаза генерации и прогресс берутся с control-endpoint генератора
        # (mode: backfill | realtime, current_timestamp, progress_pct).
        mode: str | None = None
        current_timestamp: str | None = None
        progress_pct = 0.0
        batch_size = 0
        if running:
            status = control_get()
            mode = status.get("mode")
            current_timestamp = status.get("current_timestamp")
            progress_pct = float(status.get("progress_pct", 0) or 0)
            batch_size = int(status.get("batch_size", 0))

        span_hours: float | None = None
        if max_ts and min_ts:
            span_hours = round((max_ts - min_ts).total_seconds() / 3600, 1)

        return {
            "ok": True,
            "rows_total": rows_total,
            "mode": mode,
            "current_timestamp": current_timestamp,
            "progress_pct": progress_pct,
            "batch_size": batch_size,
            "max_timestamp": str(max_ts) if max_ts else None,
            "data_span_hours": span_hours,
            "players": players,
            "anomalies": anomalies,
            "flowing": mode is not None,
            "checked_at": time.strftime("%H:%M:%S", time.localtime(now)),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


@app.get("/api/status")
def status() -> dict[str, Any]:
    available = containers()
    running = {c["service"] for c in available["containers"] if c["state"] == "running"}
    return {
        "clickhouse": check_clickhouse(),
        "superset": check_superset() if "superset" in running else {"ok": False, "error": "Контейнер остановлен"},
        "generator": check_generator("generator" in running),
        "poll_seconds": POLL_SECONDS,
    }


@app.get("/api/control")
def control_get() -> dict[str, Any]:
    """Текущее состояние генерации (прокси на control-endpoint генератора).

    Возвращает фазу (backfill|realtime), текущий таймстемп, прогресс и размер батча.
    """
    try:
        resp = requests.get(f"{GENERATOR_CONTROL_URL}/rate", timeout=3)
        return resp.json() if resp.ok else {"error": f"generator control: HTTP {resp.status_code}"}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


@app.post("/api/control")
def control_set(payload: BatchSize) -> dict[str, Any]:
    """Меняет размер батча вставки генератора на лету (batch_size)."""
    try:
        resp = requests.post(
            f"{GENERATOR_CONTROL_URL}/rate", json=payload.model_dump(), timeout=3
        )
        return resp.json() if resp.ok else {"error": f"generator control: HTTP {resp.status_code}"}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


@app.post("/api/control/stop")
def control_stop() -> dict[str, Any]:
    """Останавливает генератор (graceful shutdown через control-endpoint)."""
    try:
        resp = requests.post(f"{GENERATOR_CONTROL_URL}/stop", timeout=3)
        return resp.json() if resp.ok else {"error": f"generator control: HTTP {resp.status_code}"}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


# --- Логи контейнеров через Docker API (unix-сокет) -------------------------
DOCKER_SOCK = os.environ.get("DOCKER_SOCK", "/var/run/docker.sock")


def _docker_get(path: str) -> httpx.Response:
    transport = httpx.HTTPTransport(uds=DOCKER_SOCK)
    with httpx.Client(transport=transport, base_url="http://docker", timeout=6) as client:
        response = client.get(path)
        response.raise_for_status()
        return response


def _demux_logs(data: bytes) -> str:
    """Разбирает мультиплексированный поток логов Docker (8-байтовые фреймы)."""
    out: list[str] = []
    i = 0
    while i + 8 <= len(data):
        stream_type = data[i]
        size = int.from_bytes(data[i + 4 : i + 8], "big")
        payload = data[i + 8 : i + 8 + size]
        if stream_type in (1, 2):  # stdout / stderr
            out.append(payload.decode("utf-8", "replace"))
        i += 8 + size
    return "".join(out)


@app.get("/api/containers")
def containers() -> dict[str, Any]:
    """Список контейнеров текущего Compose-проекта."""
    try:
        data = _docker_get("/containers/json?all=1").json()
        out = []
        for c in data:
            if c.get("Labels", {}).get("com.docker.compose.project") != PROJECT:
                continue
            names = c.get("Names") or []
            name = names[0].lstrip("/") if names else c.get("Id", "")[:12]
            out.append(
                {
                    "name": name,
                    "service": c["Labels"].get("com.docker.compose.service"),
                    "image": c.get("Image"),
                    "state": c.get("State"),
                    "status": c.get("Status"),
                }
            )
        out.sort(key=lambda x: x["name"])
        return {"containers": out}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "containers": []}


@app.get("/api/logs")
def logs(
    name: str = Query(...),
    tail: int = Query(default=300, ge=10, le=5000),
) -> dict[str, Any]:
    """Последние строки логов по имени контейнера или сервиса."""
    try:
        containers_data = _docker_get("/containers/json?all=1").json()
        cid: str | None = None
        for c in containers_data:
            if c.get("Labels", {}).get("com.docker.compose.project") != PROJECT:
                continue
            names = [n.lstrip("/") for n in (c.get("Names") or [])]
            if name in names or c["Labels"].get("com.docker.compose.service") == name:
                cid = c["Id"]
                break
        if cid is None:
            return {"error": f"контейнер «{name}» не найден", "logs": ""}
        resp = _docker_get(f"/containers/{cid}/logs?stdout=1&stderr=1&tail={tail}&timestamps=1")
        raw = resp.content
        text = _demux_logs(raw) if raw else ""
        lines = [ln for ln in text.splitlines() if ln.strip()]
        return {"logs": "\n".join(lines[-tail:])}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "logs": ""}


@app.get("/api/tables")
def tables() -> dict[str, Any]:
    """Список баз и таблиц с количеством строк (безопасный allowlist по каталогу)."""
    db = CH["database"]
    try:
        rows = _ch_query(
            f"""
            SELECT database, name, total_rows
            FROM system.tables
            WHERE database = {{db:String}} AND total_rows IS NOT NULL
            ORDER BY name
            """,
            {"db": db},
        )
        out = []
        for database, name, total_rows in rows:
            if name not in TABLES:
                continue
            out.append(
                {
                    "database": database,
                    "table": name,
                    "rows": int(total_rows),
                    "url": f"/api/data?db={database}&table={name}&limit=20",
                }
            )
        return {"tables": out}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "tables": []}


@app.get("/api/filter-options")
def filter_options(
    db: str = Query(default=CH["database"]),
    table: str = Query(default="fact_combat_events"),
) -> dict[str, Any]:
    """Значения для выпадающих фильтров по выбранной таблице."""
    try:
        if db != CH["database"] or table not in TABLES:
            return {"error": "Таблица недоступна"}
        if table != "fact_combat_events":
            return {}
        return {
            "player_id": [r[0] for r in _ch_query("SELECT DISTINCT player_id FROM dim_players ORDER BY player_id")],
            "action_type": [r[0] for r in _ch_query("SELECT DISTINCT action_type FROM fact_combat_events ORDER BY action_type")],
            "server_realm": [r[0] for r in _ch_query("SELECT DISTINCT server_realm FROM dim_players ORDER BY server_realm")],
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


@app.get("/api/data")
def data(
    db: str = Query(default=CH["database"]),
    table: str = Query(default="fact_combat_events"),
    limit: int = Query(default=20, ge=1, le=500),
    from_ts: str | None = Query(default=None),
    to_ts: str | None = Query(default=None),
    player_id: int | None = Query(default=None, ge=1, le=4294967295),
    action_type: str | None = Query(default=None),
    server_realm: str | None = Query(default=None),
    is_anomaly: int | None = Query(default=None, ge=0, le=1),
    search: str | None = Query(default=None),
    agg: str | None = Query(default=None),  # None | minute | hour
) -> dict[str, Any]:
    """Превью строк таблицы с фильтрами и опциональной агрегацией по времени."""
    try:
        if db != CH["database"] or table not in TABLES:
            return {"error": "Таблица недоступна"}
        exists = _ch_query(
            "SELECT count() FROM system.tables WHERE database = {db:String} AND name = {t:String}",
            {"db": db, "t": table},
        )[0][0]
        if not exists:
            return {"error": f"Таблица {db}.{table} не найдена"}

        columns = [c[0] for c in _ch_query(f"DESCRIBE {table}")]
        colset = set(columns)

        where: list[str] = []
        params: dict[str, Any] = {}
        if from_ts and "timestamp" in colset:
            where.append("timestamp >= toDateTime64({from_ts:String}, 3, 'UTC')")
            params["from_ts"] = from_ts
        if to_ts and "timestamp" in colset:
            where.append("timestamp <= toDateTime64({to_ts:String}, 3, 'UTC')")
            params["to_ts"] = to_ts
        if player_id is not None and "player_id" in colset:
            where.append("player_id = {player_id:UInt32}")
            params["player_id"] = player_id
        if action_type and "action_type" in colset:
            where.append("action_type = {action_type:String}")
            params["action_type"] = action_type
        if server_realm:
            if "server_realm" in colset:
                where.append("server_realm = {server_realm:String}")
            elif table == "fact_combat_events":
                where.append("player_id IN (SELECT player_id FROM dim_players WHERE server_realm = {server_realm:String})")
            params["server_realm"] = server_realm
        if is_anomaly is not None and "is_anomaly" in colset:
            where.append("is_anomaly = {is_anomaly:UInt8}")
            params["is_anomaly"] = is_anomaly
        if search:
            like_cols = [c for c in ("nickname", "server_realm", "action_type") if c in colset]
            if like_cols:
                cond = " OR ".join(f"{c} ILIKE {{search:String}}" for c in like_cols)
                where.append(f"({cond})")
                params["search"] = f"%{search}%"
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""

        if agg in ("minute", "hour") and table == "fact_combat_events":
            step = "toStartOfMinute(timestamp)" if agg == "minute" else "toStartOfHour(timestamp)"
            sql = (
                f"SELECT {step} AS bucket, count() AS n, "
                f"round(avg(ping_ms), 2) AS avg_ping_ms, "
                f"round(min(ping_ms), 2) AS min_ping_ms, "
                f"round(max(ping_ms), 2) AS max_ping_ms, "
                f"countIf(is_anomaly) AS anomalies "
                f"FROM {table}{where_sql} "
                f"GROUP BY bucket ORDER BY bucket DESC LIMIT {int(limit)}"
            )
            rows = _ch_query(sql, params)
            return {
                "columns": ["bucket", "n", "avg_ping_ms", "min_ping_ms", "max_ping_ms", "anomalies"],
                "rows": rows,
                "row_count": len(rows),
                "agg": agg,
            }

        order = ""
        for col in columns:
            if col.lower() in ("timestamp", "event_time", "time"):
                order = f" ORDER BY {col} DESC"
                break
        rows = _ch_query(f"SELECT * FROM {table}{where_sql}{order} LIMIT {int(limit)}", params)
        return {
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
