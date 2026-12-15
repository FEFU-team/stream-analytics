"""Синтетический профиль активности MMORPG. Время сервера задано в UTC."""

import math
from datetime import datetime

from generator.forever import LAUNCH


def activity(ts: datetime) -> float:
    """Доля групповых активностей для персонажей начиная с уровня 13."""
    return 0.1 + 0.35 * diurnal_factor(ts)


def diurnal_factor(ts: datetime) -> float:
    """От 0 в 04:00 до 1 в 20:00. Ночной спад быстрее дневного роста."""
    hour = ts.hour + ts.minute / 60 + ts.second / 3600
    elapsed = (hour - 4) % 24
    if elapsed <= 16:
        return (1 - math.cos(math.pi * elapsed / 16)) / 2
    return (1 + math.cos(math.pi * (elapsed - 16) / 8)) / 2


def extra_event_probability(ts: datetime) -> float:
    """Шанс второго действия в интервале. В выходные выше на 15 п. п."""
    weekend_bonus = 0.15 if ts.weekday() >= 5 else 0.0
    age = (ts - LAUNCH).total_seconds() / 86400
    launch_bonus = 0.25 * max(0, 1 - age / 7) if age >= 0 else 0
    return min(1.0, 0.05 + 0.70 * diurnal_factor(ts) + weekend_bonus + launch_bonus)
