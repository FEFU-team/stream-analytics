"""Общий контракт хранения телеметрии Forever."""

from collections.abc import Iterator
from datetime import datetime
from typing import Protocol

from generator.models import CombatEvent, Player


class Repository(Protocol):
    """Справочник загружается до событий. В одну базу пишет один генератор."""

    def ensure_schema(self) -> None:
        """Подготовить хранилище без удаления существующих данных."""
        ...

    def upsert_players(self, players: list[Player]) -> None:
        """Добавить отсутствующие ID. При конфликте характеристик остановить загрузку."""
        ...

    def insert_events(self, events: list[CombatEvent]) -> None:
        """Записать пачку событий известных персонажей."""
        ...

    def max_timestamp(self) -> datetime | None:
        """Последнее сохранённое время UTC или None для пустого хранилища."""
        ...

    def close(self) -> None:
        """Освободить ресурсы подключения."""
        ...


def missing_players(known: dict[int, Player], players: list[Player]) -> dict[int, Player]:
    """Не меняем справочник задним числом: витрина уже посчитана по старым серверам."""
    missing = {}
    for player in players:
        key = player.player_id
        previous = known.get(key) or missing.get(key)
        if previous is None:
            missing[key] = player
        elif previous != player:
            raise ValueError(f"Конфликт характеристик персонажа {key}")
    return missing


def check_players(known: dict[int, Player], events: list[CombatEvent]) -> None:
    """Неизвестный ID выпал бы из INNER JOIN при заполнении витрины."""
    for event in events:
        if event.player_id not in known:
            raise ValueError(f"Неизвестный персонаж {event.player_id}")
        if event.timestamp.utcoffset() is None or event.timestamp.microsecond % 1000:
            raise ValueError("Для DateTime64(3) нужны часовой пояс и целые миллисекунды")


def event_batches(events: list[CombatEvent], limit: int) -> Iterator[list[CombatEvent]]:
    """Не делить один момент времени между вставками при возобновлении по max(timestamp)."""
    if limit < 1:
        raise ValueError("Размер батча должен быть положительным")
    start = 0
    while start < len(events):
        end = min(start + limit, len(events))
        if end < len(events) and events[end - 1].timestamp == events[end].timestamp:
            boundary = events[end].timestamp
            while end > start and events[end - 1].timestamp == boundary:
                end -= 1
            if end == start:
                # При лимите 1 пара одновременных событий записывается вместе.
                while end < len(events) and events[end].timestamp == boundary:
                    end += 1
        yield events[start:end]
        start = end
