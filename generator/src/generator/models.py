"""Модели персонажа и его активности, независимые от способа хранения."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class ActionType(StrEnum):
    """Вид активности для группировки событий."""

    RAID_BOSS = "raid_boss"
    DUNGEON = "dungeon"
    PVP = "pvp"
    QUEST = "quest"
    CRAFTING = "crafting"


@dataclass(frozen=True, slots=True)
class Player:
    """Запись справочника персонажей. Уровень хранится на момент события."""

    player_id: int
    nickname: str
    char_class: str
    faction: str
    guild_name: str
    server_realm: str


@dataclass(frozen=True, slots=True)
class CombatEvent:
    """Результат одной активности персонажа в момент timestamp (UTC).

    Урон и лечение суммируются за активность. gold_delta учитывает и расходы.
    Для крафта боевая роль и сложность отсутствуют.
    """

    event_id: UUID
    timestamp: datetime
    player_id: int
    player_level: int
    action_type: ActionType
    combat_role: str | None
    score_points: int
    damage_dealt: int
    healing_done: int
    death_count: int
    gold_delta: int
    ping_ms: int
    difficulty: str | None
    is_anomaly: bool
