"""Тестовое хранилище для небольших выборок без подключения к ClickHouse."""

from datetime import UTC, datetime

from generator.models import CombatEvent, Player
from .base import check_players, missing_players


class InMemoryRepository:
    """Хранит строки до завершения процесса и запоминает максимальное время."""

    def __init__(self) -> None:
        self.players: dict[int, Player] = {}
        self.events: list[CombatEvent] = []
        self._latest: datetime | None = None

    def ensure_schema(self) -> None:
        """Коллекции готовы к работе сразу после создания."""

    def upsert_players(self, players: list[Player]) -> None:
        self.players.update(missing_players(self.players, players))

    def insert_events(self, events: list[CombatEvent]) -> None:
        if not events:
            return
        check_players(self.players, events)
        latest = max(e.timestamp for e in events).astimezone(UTC)
        if self._latest is None or latest > self._latest:
            self._latest = latest
        self.events.extend(events)

    def max_timestamp(self) -> datetime | None:
        return self._latest

    def close(self) -> None:
        """Данные остаются доступны тесту после остановки сервиса."""
