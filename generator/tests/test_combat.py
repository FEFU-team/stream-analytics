"""Проверки правил выбора без создания потока событий."""

import unittest
from datetime import timedelta
from unittest.mock import Mock

from generator.forever import LAUNCH, Profile
from generator.generation.combat import ParticipantPool, choose_role
from generator.models import ActionType, Player


class CombatTests(unittest.TestCase):
    def setUp(self):
        self.players = [
            Player(i, f"Hero{i}", "Warrior", "Alliance", "Nova", "Gordunni")
            for i in range(1, 4)
        ]
        self.later = LAUNCH + timedelta(days=1)
        self.pool = ParticipantPool([
            (self.players[1], Profile(self.later, 2, 36)),
            (self.players[0], Profile(LAUNCH, 1, 65)),
            (self.players[2], Profile(self.later, 4, 20)),
        ])

    def test_eligibility(self):
        rng = Mock()
        rng.randrange.return_value = 0
        self.assertEqual(self.pool.choose(LAUNCH - timedelta(seconds=1), True, rng), ())
        only = self.pool.choose(LAUNCH, True, rng)
        self.assertEqual([p for p, _ in only], self.players[:1])
        rng.randrange.assert_called_once_with(1)

    def test_all_weighted_pairs(self):
        tickets = [1, 2, 2, 3, 3, 3, 3]
        for i, first in enumerate(tickets):
            remaining = [number for number in tickets if number != first]
            for j, second in enumerate(remaining):
                rng = Mock()
                rng.randrange.side_effect = [i, j]
                pair = self.pool.choose(self.later, True, rng)
                self.assertEqual([p.player_id for p, _ in pair], [first, second])
                self.assertEqual(rng.randrange.call_args.args, (len(remaining),))

    def test_activity_roles(self):
        for name in ("Mage", "Warrior", "Priest", "Paladin", "Rogue"):
            self.assertIsNone(choose_role(name, ActionType.CRAFTING, 0))
            self.assertEqual(choose_role(name, ActionType.QUEST, 0), "DPS")
            self.assertEqual(choose_role(name, ActionType.RAID_BOSS, 0.9), "DPS")
        self.assertEqual(choose_role("Warrior", ActionType.DUNGEON, 0.59), "Tank")
        self.assertEqual(choose_role("Priest", ActionType.DUNGEON, 0.69), "Healer")
        self.assertEqual(choose_role("Paladin", ActionType.DUNGEON, 0.4), "Healer")
        self.assertEqual(choose_role("Paladin", ActionType.DUNGEON, 0.7), "DPS")
