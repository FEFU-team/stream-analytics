"""Проверки правил на одной вручную заданной записи без запуска генератора."""

import unittest
from dataclasses import replace
from datetime import timedelta
from uuid import UUID

from generator.generation.anomalies import (
    AnomalyKind, AnomalyPolicy, BOSS_OUTAGE_END, BOSS_OUTAGE_START,
    LOOT_SURGE_END, LOOT_SURGE_START, ZERO_XP_END, ZERO_XP_START,
)
from generator.models import ActionType, CombatEvent


class AnomalyTests(unittest.TestCase):
    policy = AnomalyPolicy(0.02, strength=12)
    realms = ("Gordunni", "Warsong", "Silvermoon")
    event = CombatEvent(UUID(int=1), LOOT_SURGE_START, 1, 25, ActionType.DUNGEON,
                        "DPS", 60, 10000, 0, 0, 30, 40, None, False)

    def decide(self, event, realm="Warsong", roll=0.5):
        return self.policy.decide(event, realm, roll, self.realms)

    def test_combined_spike_and_loot(self):
        kinds = self.decide(self.event, roll=0.01)
        self.assertEqual(kinds, AnomalyKind.EXTRA_LOOT | AnomalyKind.DAMAGE_SPIKE)
        result = self.policy.apply(self.event, kinds)
        self.assertEqual((result.gold_delta, result.damage_dealt), (530, 120000))
        self.assertTrue(result.is_anomaly)
        self.assertFalse(self.event.is_anomaly)

    def test_probability_and_crafting(self):
        event = replace(self.event, timestamp=LOOT_SURGE_END)
        self.assertEqual(self.decide(event, roll=0.02), AnomalyKind.NONE)
        craft = replace(event, action_type=ActionType.CRAFTING, damage_dealt=0, combat_role=None)
        self.assertEqual(self.decide(craft, roll=0), AnomalyKind.NONE)

    def test_time_boundaries(self):
        for start, end, realm, kind in [
            (LOOT_SURGE_START, LOOT_SURGE_END, "Warsong", AnomalyKind.EXTRA_LOOT),
            (ZERO_XP_START, ZERO_XP_END, "Warsong", AnomalyKind.ZERO_SCORE),
            (BOSS_OUTAGE_START, BOSS_OUTAGE_END, "Gordunni", AnomalyKind.MISSING_EVENT),
        ]:
            for ts, active in [(start - timedelta(milliseconds=1), False), (start, True),
                               (end - timedelta(milliseconds=1), True), (end, False)]:
                with self.subTest(ts=ts):
                    self.assertEqual(kind in self.decide(replace(self.event, timestamp=ts), realm), active)

    def test_score_only_below_cap(self):
        event = replace(self.event, timestamp=ZERO_XP_START)
        self.assertEqual(self.policy.apply(event, self.decide(event)).score_points, 0)
        self.assertEqual(self.decide(replace(event, player_level=60)), AnomalyKind.NONE)

    def test_missing_only_target_dungeon(self):
        event = replace(self.event, timestamp=BOSS_OUTAGE_START)
        self.assertIsNone(self.policy.apply(event, self.decide(event, "Gordunni", 0)))
        self.assertEqual(self.decide(event), AnomalyKind.NONE)
        quest = replace(event, action_type=ActionType.QUEST)
        self.assertEqual(self.decide(quest, "Gordunni"), AnomalyKind.NONE)

    def test_ping_on_one_realm(self):
        event = replace(self.event, timestamp=BOSS_OUTAGE_START.replace(minute=45))
        self.assertEqual(self.policy.apply(event, self.decide(event)).ping_ms, 540)
        self.assertEqual(self.decide(event, "Gordunni"), AnomalyKind.NONE)
