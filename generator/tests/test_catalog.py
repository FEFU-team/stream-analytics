import unittest
from collections import defaultdict

from generator.generation.catalog import CLASSES, PlayerCatalog


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = PlayerCatalog(10000)

    def test_legacy_players(self):
        for p in self.catalog.players[:120]:
            i = p.player_id
            self.assertEqual(p.nickname, f"Hero{i:03}")
            self.assertEqual(p.char_class, ("Warrior", "Mage", "Priest", "Rogue", "Paladin")[i % 5])
            self.assertEqual(p.faction, ("Alliance", "Horde")[i % 2])
            self.assertEqual(p.guild_name, ("Aurora", "Tempest", "Ember", "Nova")[i % 4])
            self.assertEqual(p.server_realm, ("Gordunni", "Warsong", "Silvermoon")[i % 3])

    def test_growth_preserves_existing_ids(self):
        self.assertEqual(PlayerCatalog(500).players, self.catalog.players[:500])
        self.assertEqual(len({p.player_id for p in self.catalog.players}), 10000)
        self.assertEqual(len({p.nickname for p in self.catalog.players}), 10000)

    def test_realm_and_guild_distribution(self):
        self.assertEqual(len(self.catalog.realms), 5)
        self.assertEqual(len({p.guild_name for p in self.catalog.players}), 100)
        memberships = defaultdict(set)
        classes = defaultdict(set)
        for p in self.catalog.players[120:]:
            memberships[p.guild_name].add((p.server_realm, p.faction))
            classes[p.server_realm].add(p.char_class)
        self.assertTrue(all(len(group) == 1 for group in memberships.values()))
        for realm in self.catalog.realms:
            self.assertEqual(classes[realm], set(CLASSES))

    def test_small_catalog(self):
        self.assertEqual(PlayerCatalog(1).realms, ("Warsong",))
        with self.assertRaises(ValueError):
            PlayerCatalog(0)
