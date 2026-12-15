"""Пакетная запись телеметрии в ClickHouse через clickhouse-connect."""

from dataclasses import fields
from datetime import UTC, datetime, timedelta
from operator import attrgetter
from pathlib import Path
from typing import TYPE_CHECKING

from generator.config import ClickHouseSettings
from generator.models import CombatEvent, Player
from .base import check_players, missing_players

if TYPE_CHECKING:
    from clickhouse_connect.driver.client import Client

PLAYER_COLUMNS = tuple(f.name for f in fields(Player))
EVENT_COLUMNS = tuple(f.name for f in fields(CombatEvent))
player_row = attrgetter(*PLAYER_COLUMNS)
event_row = attrgetter(*EVENT_COLUMNS)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class ClickHouseRepository:
    """Открывает соединение при инициализации схемы и переиспользует для вставок."""

    def __init__(self, settings: ClickHouseSettings) -> None:
        self._settings = settings
        self._client: "Client | None" = None
        self._players: dict[int, Player] = {}

    def _connect(self, database: str) -> "Client":
        import clickhouse_connect

        cfg = self._settings
        return clickhouse_connect.get_client(host=cfg.host, port=cfg.port, username=cfg.user,
                                             password=cfg.password, database=database)

    def _conn(self) -> "Client":
        if self._client is None:
            raise RuntimeError("Перед записью вызовите ensure_schema()")
        return self._client

    def ensure_schema(self) -> None:
        if self._client is None:
            with self._connect("default") as admin:
                admin.command("CREATE DATABASE IF NOT EXISTS {db:Identifier}",
                              parameters={"db": self._settings.database})
            self._client = self._connect(self._settings.database)
        sql = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        for statement in sql.split(";"):
            if statement.strip():
                self._conn().command(statement)

    def upsert_players(self, players: list[Player]) -> None:
        """Перечитать справочник и после повтора запроса добавить только недостающие ID."""
        db = self._conn()
        rows = db.query("SELECT " + ", ".join(PLAYER_COLUMNS) + " FROM dim_players").result_rows
        known = {}
        for row in rows:
            player = Player(*row)
            if player.player_id in known:
                raise ValueError(f"Повтор player_id={player.player_id} в dim_players")
            known[player.player_id] = player
        missing = missing_players(known, players)
        if missing:
            db.insert("dim_players", [player_row(p) for p in missing.values()], column_names=PLAYER_COLUMNS)
        known.update(missing)
        self._players = known

    def insert_events(self, events: list[CombatEvent]) -> None:
        if not events:
            return
        check_players(self._players, events)
        self._conn().insert("fact_combat_events", [event_row(e) for e in events],
                            column_names=EVENT_COLUMNS)

    def max_timestamp(self) -> datetime | None:
        last_ms = self._conn().query(
            "SELECT maxOrNull(toUnixTimestamp64Milli(timestamp)) FROM fact_combat_events"
        ).result_rows[0][0]
        return EPOCH + timedelta(milliseconds=last_ms) if last_ms is not None else None

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
            self._players.clear()
