import os
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from generator.config import ClickHouseSettings, GeneratorSettings, get_settings


class ConfigTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_defaults(self):
        g = GeneratorSettings(_env_file=None)
        self.assertEqual((g.player_count, g.batch_size, g.seed), (120, 1000, 42))
        self.assertEqual(g.history_step, timedelta(minutes=1))
        self.assertEqual(g.live_step, timedelta(seconds=1))
        self.assertEqual(g.control_port, 0)
        self.assertEqual(ClickHouseSettings(_env_file=None).database, "analytics")

    def test_env_precedence_and_utc(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text(
                "GENERATOR_BATCH_SIZE=50\nGENERATOR_BACKFILL_START=2026-12-01T10:00:00+10:00\n"
                "CLICKHOUSE_USER=reader\nCLICKHOUSE_PASSWORD=hidden-test-value\n"
                "SUPERSET_SECRET_KEY=unused\n", encoding="utf-8",
            )
            os.environ["GENERATOR_BATCH_SIZE"] = "25"
            g = GeneratorSettings(_env_file=path)
            db = ClickHouseSettings(_env_file=path)
            self.assertEqual(g.batch_size, 25)
            self.assertEqual(g.backfill_start, datetime(2026, 12, 1, tzinfo=UTC))
            self.assertEqual(db.user, "reader")
            self.assertNotIn("hidden-test-value", repr(db))

    def test_millisecond_resolution(self):
        for args in ({"backfill_start": "2026-12-01T12:00:00.0001Z"},
                     {"backfill_step_seconds": 0.3205}, {"realtime_step_seconds": 0.0015}):
            with self.assertRaises(ValueError):
                GeneratorSettings(_env_file=None, **args)
        g = GeneratorSettings(_env_file=None, backfill_step_seconds=0.32)
        self.assertEqual(g.history_step, timedelta(milliseconds=320))

    def test_invalid_ports(self):
        with self.assertRaises(ValueError):
            ClickHouseSettings(_env_file=None, port=0)
        with self.assertRaises(ValueError):
            GeneratorSettings(_env_file=None, control_port=65536)

    def test_cached_settings(self):
        get_settings.cache_clear()
        self.addCleanup(get_settings.cache_clear)
        with patch("generator.config.GeneratorSettings") as generator, patch(
            "generator.config.ClickHouseSettings"
        ) as database:
            self.assertIs(get_settings(), get_settings())
            generator.assert_called_once()
            database.assert_called_once()
