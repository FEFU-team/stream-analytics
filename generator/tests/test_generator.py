import os
import re
import unittest
from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from generator.config import GeneratorSettings
from generator.control import GeneratorStatus
from generator.generation.anomalies import AnomalyPolicy
from generator.generation.catalog import PlayerCatalog
from generator.generation.combat import BatchGenerator
from generator.models import ActionType, CombatEvent, Player
from generator.repository.in_memory import InMemoryRepository
from generator.retry import RetryPolicy
from generator.service.generator import GeneratorService


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.g = GeneratorSettings(_env_file=None)
        self.stop = Event()
        self.db = InMemoryRepository()
        self.batch = BatchGenerator(PlayerCatalog(120), 42, AnomalyPolicy(0.02))
        self.status = GeneratorStatus(2)
        self.service = GeneratorService(
            settings=self.g, batch_generator=self.batch, repository=self.db,
            retry=RetryPolicy(self.stop), stop_event=self.stop, status=self.status,
            clock=lambda: self.g.backfill_start + timedelta(minutes=3),
        )

    def test_expand_catalog(self):
        with patch.dict(os.environ, {"GENERATOR_PLAYER_COUNT": "10000"}, clear=True):
            catalog = PlayerCatalog(GeneratorSettings(_env_file=None).player_count)
        self.db.upsert_players(self.batch.players)
        self.db.upsert_players(catalog.players)
        self.assertEqual(len(self.db.players), 10000)
        self.assertEqual(catalog.players[:120], self.batch.players)

    def test_invalid_settings(self):
        for invalid in [dict(player_count=0), dict(batch_size=10001),
                        dict(anomaly_probability=-1), dict(realtime_step_seconds=0)]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                GeneratorSettings(_env_file=None, **invalid)

    def test_resume_and_limit_to_clock(self):
        self.service.run_once()
        self.assertEqual(len(self.db.events), 2)
        self.status.set_batch_size(100)
        self.service.run_once()
        self.service.run_once()
        self.assertEqual([e.timestamp for e in self.db.events],
                         [self.g.backfill_start + timedelta(minutes=i) for i in range(4)])
        self.assertEqual(self.status.as_dict()["progress_pct"], 100)

    def test_empty_batch_advances(self):
        with patch.object(self.batch, "generate_sequence", return_value=[]) as generate:
            self.assertEqual(self.service._backfill(self.g.backfill_start),
                             self.g.backfill_start + timedelta(minutes=4))
            self.assertEqual(generate.call_count, 2)
        self.assertFalse(self.db.events)

    def test_realtime_stops_after_one_event(self):
        self.service._initialize()
        with patch.object(self.stop, "wait", side_effect=lambda _: self.stop.set()):
            self.service._run_realtime(self.g.backfill_start)
        self.assertEqual(len(self.db.events), 1)
        self.assertEqual(self.status.as_dict()["mode"], "realtime")

    def test_retry(self):
        operation = Mock(side_effect=[OSError(), OSError(), 7])
        with patch.object(self.stop, "wait") as wait:
            self.assertEqual(RetryPolicy(self.stop).call(operation), 7)
            self.assertEqual([c.args[0] for c in wait.call_args_list], [1, 2])

    def test_historical_scenarios(self):
        from generator.generation.anomalies import BOSS_OUTAGE_START, LOOT_SURGE_START, ZERO_XP_START
        def window(start):
            return self.batch.generate_sequence(start, 1000, timedelta(seconds=1))
        zero = [e for e in window(ZERO_XP_START) if e.score_points == 0]
        loot = [e for e in window(LOOT_SURGE_START) if e.gold_delta >= 500]
        self.assertTrue(zero and loot)
        self.assertTrue(all(e.is_anomaly and e.action_type == ActionType.DUNGEON for e in zero + loot))
        self.assertLess(len(window(BOSS_OUTAGE_START)), 1000)

    def test_batch_boundaries(self):
        start = self.g.backfill_start
        step = timedelta(milliseconds=320)
        self.batch.seasonal_volume = True
        whole = self.batch.generate_sequence(start, 20, step)
        split = self.batch.generate_sequence(start, 7, step)
        split += self.batch.generate_sequence(start + 7 * step, 13, step)
        self.assertEqual(whole, split)

    def test_event_model(self):
        event = self.batch.generate_sequence(self.g.backfill_start, 1, self.g.history_step)[0]
        self.assertIsInstance(event.action_type, ActionType)
        self.assertIn(str(event.action_type), {"quest", "crafting"})
        with self.assertRaises(FrozenInstanceError):
            event.score_points = 0

    def test_schema_fields(self):
        schema = Path(__file__).parents[1] / "src/generator/repository/schema.sql"
        sql = schema.read_text()
        for table, model in [("dim_players", Player), ("fact_combat_events", CombatEvent)]:
            body = sql.split(table + " (", 1)[1].split(") ENGINE", 1)[0]
            names = re.findall(r"(?:^|,)\s*(\w+)\s+\w+", body)
            self.assertEqual(names, [f.name for f in fields(model)])

