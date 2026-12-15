"""Календарь WoW: Forever и синтетические профили участников."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from random import Random

LAUNCH = datetime(2026, 11, 4, 23, tzinfo=UTC)
# Дата открытия по Blizzard. Полночь UTC выбрана для модели.
RAIDS_OPEN = datetime(2026, 12, 9, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Profile:
    joined: datetime
    weight: int
    days_to_cap: int

    def level_at(self, ts: datetime) -> int:
        """Быстрый старт, затем постепенное замедление прокачки."""
        if ts < self.joined:
            raise ValueError("Персонаж ещё не вступил в игру")
        progress = (ts - self.joined).total_seconds() / (86400 * self.days_to_cap)
        return 60 if progress >= 1 else 1 + int(59 * progress ** 0.7)


def profile_for(player_id: int) -> Profile:
    """Один профиль на ID независимо от размера справочника и батча."""
    rng = Random(f"forever-{player_id}")
    day = 0 if player_id == 1 or rng.random() < 0.45 else rng.randint(1, 35)
    weight, days = rng.choices(((1, 65), (2, 36), (4, 20)), weights=(5, 4, 1))[0]
    return Profile(LAUNCH + timedelta(days=day), weight, days)
