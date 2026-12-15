"""Фиксированные строки и имитация драйвера, без запуска генератора и ClickHouse."""

import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, call
from uuid import UUID

from generator.config import ClickHouseSettings
from generator.models import ActionType, CombatEvent, Player
from generator.repository.base import event_batches
from generator.repository.clickhouse import ClickHouseRepository, EVENT_COLUMNS, PLAYER_COLUMNS, player_row
from generator.repository.in_memory import InMemoryRepository

PLAYER = Player(1, "Hero001", "Mage", "Horde", "Tempest", "Warsong")
AT = datetime(2026, 12, 10, 12, 0, 0, 320000, tzinfo=UTC)
EVENT = CombatEvent(UUID(int=1), AT, 1, 30, ActionType.QUEST, "DPS",
                    50, 10000, 0, 0, 5, 40, None, False)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.memory = InMemoryRepository()
        self.ch = ClickHouseRepository(ClickHouseSettings(_env_file=None, database="test_db"))
        self.admin = MagicMock()
        self.db = MagicMock()
        self.db.query.return_value.result_rows = []
        self.ch._connect = MagicMock(side_effect=[self.admin, self.db])
        self.ch.ensure_schema()

    def test_schema_and_lifecycle(self):
        self.ch.ensure_schema()
        self.assertEqual(self.ch._connect.call_args_list, [call("default"), call("test_db")])
        self.admin.__enter__.return_value.command.assert_called_once_with(
            "CREATE DATABASE IF NOT EXISTS {db:Identifier}", parameters={"db": "test_db"})
        self.assertEqual(self.db.command.call_count, 6)
        self.ch.close()
        self.ch.close()
        self.db.close.assert_called_once()
        with self.assertRaises(RuntimeError):
            self.ch.max_timestamp()

    def test_repeat_catalog(self):
        for repo in (self.memory, self.ch):
            repo.upsert_players([PLAYER, PLAYER])
            self.db.query.return_value.result_rows = [player_row(PLAYER)]
            repo.upsert_players([PLAYER])
            with self.assertRaises(ValueError):
                repo.upsert_players([replace(PLAYER, server_realm="Gordunni")])
            self.db.query.return_value.result_rows = []
        self.db.insert.assert_called_once_with("dim_players", [player_row(PLAYER)],
                                               column_names=PLAYER_COLUMNS)
        self.assertEqual(self.memory.players, {1: PLAYER})

    def test_duplicate_in_database(self):
        self.db.query.return_value.result_rows = [player_row(PLAYER)] * 2
        with self.assertRaises(ValueError):
            self.ch.upsert_players([PLAYER])
        self.db.insert.assert_not_called()

    def test_invalid_batch_is_rejected_before_insert(self):
        for repo in (self.memory, self.ch):
            repo.upsert_players([PLAYER])
            self.db.insert.reset_mock()
            repo.insert_events([])
            for invalid in (replace(EVENT, player_id=2), replace(EVENT, timestamp=AT.replace(tzinfo=None)),
                            replace(EVENT, timestamp=AT.replace(microsecond=1))):
                with self.assertRaises(ValueError):
                    repo.insert_events([EVENT, invalid])
            self.db.insert.assert_not_called()
            self.assertEqual(self.memory.events, [])

    def test_timestamp_and_insert(self):
        self.db.query.return_value.result_rows = [(None,)]
        self.assertIsNone(self.ch.max_timestamp())
        self.assertIsNone(self.memory.max_timestamp())
        self.db.query.return_value.result_rows = []
        older = replace(EVENT, event_id=UUID(int=2), timestamp=AT - timedelta(milliseconds=320))
        for repo in (self.memory, self.ch):
            repo.upsert_players([PLAYER])
            repo.insert_events([EVENT, older])
        self.db.query.return_value.result_rows = [(int(AT.timestamp()) * 1000 + 320,)]
        self.assertEqual(self.ch.max_timestamp(), AT)
        self.assertEqual(self.memory.max_timestamp(), AT)
        args = self.db.insert.call_args
        self.assertEqual(args.args[0], "fact_combat_events")
        self.assertEqual(args.kwargs["column_names"], EVENT_COLUMNS)
        self.assertEqual(len(args.args[1]), 2)
        self.assertEqual(CombatEvent(*args.args[1][0]), EVENT)

    def test_equal_timestamps_stay_together(self):
        rows = [replace(EVENT, event_id=UUID(int=i), timestamp=AT + timedelta(seconds=s))
                for i, s in enumerate([0, 1, 1, 2, 3, 3, 4])]
        for limit in range(1, 9):
            chunks = list(event_batches(rows, limit))
            self.assertEqual([e for chunk in chunks for e in chunk], rows)
            self.assertTrue(all(len(chunk) <= max(2, limit) for chunk in chunks))
            for left, right in zip(chunks, chunks[1:]):
                self.assertLess(left[-1].timestamp, right[0].timestamp)
