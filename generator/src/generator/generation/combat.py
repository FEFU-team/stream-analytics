"""Выбор участников и активностей в зависимости от этапа развития мира."""

from bisect import bisect_right
from datetime import UTC, datetime, timedelta
from itertools import accumulate
from random import Random
from uuid import UUID

from generator.forever import LAUNCH, RAIDS_OPEN, Profile, profile_for
from generator.models import ActionType, CombatEvent, Player
from .anomalies import AnomalyPolicy
from .catalog import PlayerCatalog
from .metrics import CombatContext, DamageSampler, GoldSampler, HealingSampler, MetricSampler
from .seasonality import activity, extra_event_probability


class ParticipantPool:
    """Выбор по весу среди вступивших в игру, без повторов в одном интервале."""

    def __init__(self, participants: list[tuple[Player, Profile]]) -> None:
        self.participants = sorted(participants, key=lambda pair: pair[1].joined)
        self.joined = [profile.joined for _, profile in self.participants]
        self.weights = list(accumulate(profile.weight for _, profile in self.participants))

    def choose(self, ts: datetime, extra: bool, rng: Random) -> tuple[tuple[Player, Profile], ...]:
        available = bisect_right(self.joined, ts)
        if not available:
            return ()
        total = self.weights[available - 1]
        first = bisect_right(self.weights, rng.randrange(total))
        if not extra or available == 1:
            return (self.participants[first],)

        # Пропускаем весь диапазон веса первого игрока без повторных попыток.
        weight = self.participants[first][1].weight
        ticket = rng.randrange(total - weight)
        if ticket >= self.weights[first] - weight:
            ticket += weight
        second = bisect_right(self.weights, ticket)
        return self.participants[first], self.participants[second]


def choose_action(ts: datetime, level: int, roll: float) -> ActionType:
    """Один случайный выбор с учётом уровня, времени суток и открытия рейдов."""
    group = activity(ts) if level >= 13 else 0
    if level == 60 and ts >= RAIDS_OPEN and roll < group * 0.45:
        return ActionType.RAID_BOSS
    if roll < group:
        return ActionType.DUNGEON
    if roll >= 0.85:
        return ActionType.CRAFTING
    if level >= 10 and roll >= 0.65:
        return ActionType.PVP
    return ActionType.QUEST


def choose_role(char_class: str, action: ActionType, roll: float) -> str | None:
    """Условное распределение ролей по активности, без симуляции состава группы."""
    if action == ActionType.CRAFTING:
        return None
    if action == ActionType.QUEST:
        return "DPS"
    if char_class == "Warrior" and roll < 0.6:
        return "Tank"
    if char_class == "Paladin":
        if roll < 0.4:
            return "Tank"
        if roll < 0.7:
            return "Healer"
    if char_class == "Priest" and roll < 0.7:
        return "Healer"
    return "DPS"


class CombatEventGenerator:
    """Собирает результат активности и применяет политику аномалий."""

    def __init__(self, policy: AnomalyPolicy, damage: MetricSampler, healing: MetricSampler):
        self.policy = policy
        self.damage = damage
        self.healing = healing
        self.gold = GoldSampler()

    def generate(self, ts: datetime, player: Player, rng: Random,
                 realms: tuple[str, ...], profile: Profile) -> CombatEvent | None:
        level = profile.level_at(ts)
        action = choose_action(ts, level, rng.random())
        fighting = action != ActionType.CRAFTING
        role = choose_role(player.char_class, action, rng.random())
        ctx = CombatContext(level, role, action)
        damage = self.damage.sample(ctx, rng)
        healing = self.healing.sample(ctx, rng)
        roll = rng.random() if fighting else 1.0
        event = CombatEvent(
            event_id=UUID(int=rng.getrandbits(128), version=4), timestamp=ts,
            player_id=player.player_id, player_level=level, action_type=action, combat_role=role,
            score_points=ctx.scale * rng.randint(10, 100), damage_dealt=damage, healing_done=healing,
            death_count=int(fighting and rng.random() < 0.05 * ctx.scale),
            gold_delta=self.gold.sample(ctx, rng), ping_ms=rng.randint(25, 65),
            difficulty=None, is_anomaly=False,
        )
        kinds = self.policy.decide(event, player.server_realm, roll, realms)
        return self.policy.apply(event, kinds)


class BatchGenerator:
    """Собирает интервалы по времени UTC независимо от границ батчей."""

    def __init__(self, catalog: PlayerCatalog, seed: int, policy: AnomalyPolicy,
                 *, seasonal_volume: bool = False):
        self.seasonal_volume = seasonal_volume
        self.players = catalog.players
        self.realms = catalog.realms
        self.seed = seed
        self.events = CombatEventGenerator(policy, DamageSampler(), HealingSampler())
        # Профили и накопленные веса вычисляются один раз для всего потока.
        self.pool = ParticipantPool([(p, profile_for(p.player_id)) for p in self.players])

    def generate_sequence(self, start: datetime, count: int, step: timedelta) -> list[CombatEvent]:
        if start.utcoffset() is None:
            raise ValueError("Для начала интервала нужен часовой пояс")
        start = start.astimezone(UTC)
        if start < LAUNCH:
            raise ValueError("События Forever до запуска недопустимы")
        if step <= timedelta(0) or count < 0:
            raise ValueError("Шаг должен быть положительным, число интервалов неотрицательным")
        if start.microsecond % 1000 or step.microseconds % 1000:
            raise ValueError("Начало и шаг должны быть кратны миллисекунде")
        batch = []
        for i in range(count):
            ts = start + i * step
            rng = Random(f"{self.seed}-{ts.isoformat()}")
            extra = self.seasonal_volume and rng.random() < extra_event_probability(ts)
            for player, profile in self.pool.choose(ts, extra, rng):
                event = self.events.generate(ts, player, rng, self.realms, profile)
                if event is not None:
                    batch.append(event)
        return batch
