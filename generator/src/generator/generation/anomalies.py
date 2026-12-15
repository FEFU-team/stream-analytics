"""Правила отклонений в телеметрии Forever. Границы окон заданы в UTC."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import Flag, auto

from generator.models import ActionType, CombatEvent

BOSS_OUTAGE_START = datetime(2026, 12, 1, 20, tzinfo=UTC)
BOSS_OUTAGE_END = datetime(2026, 12, 1, 20, 30, tzinfo=UTC)
LOOT_SURGE_START = datetime(2026, 11, 15, 18, tzinfo=UTC)
LOOT_SURGE_END = datetime(2026, 11, 15, 22, tzinfo=UTC)
ZERO_XP_START = datetime(2026, 11, 14, 18, tzinfo=UTC)
ZERO_XP_END = datetime(2026, 11, 14, 22, tzinfo=UTC)


class AnomalyKind(Flag):
    """В одной записи могут одновременно отклониться несколько метрик."""

    NONE = 0
    DAMAGE_SPIKE = auto()
    HIGH_PING = auto()
    EXTRA_LOOT = auto()
    ZERO_SCORE = auto()
    MISSING_EVENT = auto()


@dataclass(frozen=True, slots=True)
class AnomalyPolicy:
    """Вероятность и множитель относятся только к случайному выбросу урона."""

    probability: float
    boss_outage: bool = True
    strength: int = 50

    def decide(self, event: CombatEvent, realm: str, roll: float,
               realms: tuple[str, ...]) -> AnomalyKind:
        """Выбирает сценарии, не изменяя исходное событие."""
        ts = event.timestamp
        dungeon = event.action_type == ActionType.DUNGEON
        if (self.boss_outage and dungeon and realm == "Gordunni"
                and BOSS_OUTAGE_START <= ts < BOSS_OUTAGE_END):
            return AnomalyKind.MISSING_EVENT
        kinds = AnomalyKind.NONE
        if event.damage_dealt > 0 and roll < self.probability:
            kinds |= AnomalyKind.DAMAGE_SPIKE
        if ts.minute == 45 and realm == realms[ts.day % len(realms)]:
            kinds |= AnomalyKind.HIGH_PING
        if dungeon and realm == "Warsong" and LOOT_SURGE_START <= ts < LOOT_SURGE_END:
            kinds |= AnomalyKind.EXTRA_LOOT
        if dungeon and event.player_level < 60 and ZERO_XP_START <= ts < ZERO_XP_END:
            kinds |= AnomalyKind.ZERO_SCORE
        return kinds

    def apply(self, event: CombatEvent, kinds: AnomalyKind) -> CombatEvent | None:
        """Возвращает изменённую копию или пропускает событие подземелья."""
        if AnomalyKind.MISSING_EVENT in kinds:
            return None
        if not kinds:
            return event
        return replace(
            event,
            score_points=0 if AnomalyKind.ZERO_SCORE in kinds else event.score_points,
            damage_dealt=event.damage_dealt * (self.strength if AnomalyKind.DAMAGE_SPIKE in kinds else 1),
            gold_delta=event.gold_delta + (500 if AnomalyKind.EXTRA_LOOT in kinds else 0),
            ping_ms=event.ping_ms + (500 if AnomalyKind.HIGH_PING in kinds else 0),
            is_anomaly=True,
        )
