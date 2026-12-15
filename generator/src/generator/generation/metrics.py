"""Условные показатели за одну активность, без привязки к реальному DPS."""

from dataclasses import dataclass
from random import Random
from typing import Protocol

from generator.models import ActionType


@dataclass(frozen=True, slots=True)
class CombatContext:
    level: int
    role: str | None
    action: ActionType

    @property
    def scale(self) -> int:
        if self.action == ActionType.RAID_BOSS:
            return 5
        if self.action == ActionType.DUNGEON:
            return 3
        return 1


class MetricSampler(Protocol):
    def sample(self, ctx: CombatContext, rng: Random) -> int: ...


class DamageSampler:
    def sample(self, ctx: CombatContext, rng: Random) -> int:
        if ctx.role is None:
            return 0
        return ctx.scale * ctx.level * rng.randint(80, 140) * (3 if ctx.role == "DPS" else 1)


class HealingSampler:
    def sample(self, ctx: CombatContext, rng: Random) -> int:
        return ctx.scale * ctx.level * rng.randint(120, 250) if ctx.role == "Healer" else 0


class GoldSampler:
    """Изменение золота с учётом затрат на ремесло и наград за группы."""

    def sample(self, ctx: CombatContext, rng: Random) -> int:
        if ctx.action == ActionType.CRAFTING:
            return rng.randint(-2 * ctx.level, ctx.level)
        return ctx.scale * rng.randint(0, ctx.level)
