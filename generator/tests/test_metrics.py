import unittest
from datetime import timedelta
from random import Random

from generator.forever import LAUNCH, RAIDS_OPEN, Profile
from generator.generation.combat import choose_action
from generator.generation.metrics import CombatContext, DamageSampler, GoldSampler, HealingSampler
from generator.generation.seasonality import extra_event_probability
from generator.models import ActionType


class MetricTests(unittest.TestCase):
    def test_progression(self):
        for days in (20, 36, 65):
            profile = Profile(LAUNCH, 1, days)
            with self.assertRaises(ValueError):
                profile.level_at(LAUNCH - timedelta(seconds=1))
            levels = [profile.level_at(LAUNCH + timedelta(days=i)) for i in range(days + 2)]
            self.assertEqual(levels, sorted(levels))
            self.assertEqual(levels[0], 1)
            self.assertLess(levels[days - 1], 60)
            self.assertEqual(levels[days:], [60, 60])

    def test_raid_and_dungeon_access(self):
        self.assertEqual(choose_action(RAIDS_OPEN, 12, 0), ActionType.QUEST)
        self.assertEqual(choose_action(RAIDS_OPEN, 13, 0), ActionType.DUNGEON)
        self.assertEqual(choose_action(RAIDS_OPEN, 59, 0), ActionType.DUNGEON)
        self.assertEqual(choose_action(RAIDS_OPEN, 60, 0), ActionType.RAID_BOSS)
        before = RAIDS_OPEN - timedelta(seconds=1)
        self.assertEqual(choose_action(before, 60, 0), ActionType.DUNGEON)

    def test_launch_bonus(self):
        self.assertAlmostEqual(extra_event_probability(LAUNCH) -
                               extra_event_probability(LAUNCH + timedelta(days=7)), 0.25)

    def test_crafting(self):
        ctx = CombatContext(60, None, ActionType.CRAFTING)
        for metric in (DamageSampler(), HealingSampler()):
            self.assertEqual(metric.sample(ctx, Random(42)), 0)

    def test_rewards_below_loot_anomaly(self):
        for action in ActionType:
            ctx = CombatContext(60, "DPS", action)
            self.assertLess(GoldSampler().sample(ctx, Random(42)), 500)
