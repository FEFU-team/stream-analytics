import unittest
from datetime import UTC, datetime, timedelta

from generator.generation.seasonality import diurnal_factor, extra_event_probability


class SeasonalityTests(unittest.TestCase):
    def test_daily_extremes(self):
        monday = datetime(2026, 12, 14, tzinfo=UTC)
        self.assertEqual(diurnal_factor(monday.replace(hour=4)), 0)
        self.assertEqual(diurnal_factor(monday.replace(hour=20)), 1)
        self.assertAlmostEqual(extra_event_probability(monday.replace(hour=12)), 0.4)

    def test_weekend_bonus(self):
        friday = datetime(2026, 12, 11, 20, tzinfo=UTC)
        for day, expected in enumerate((0.75, 0.9, 0.9, 0.75)):
            self.assertAlmostEqual(extra_event_probability(friday + timedelta(days=day)), expected)

    def test_weekly_period_and_bounds(self):
        start = datetime(2026, 12, 7, tzinfo=UTC)
        for minute in range(7 * 24 * 60):
            ts = start + timedelta(minutes=minute)
            p = extra_event_probability(ts)
            self.assertTrue(0 <= p <= 1)
            self.assertEqual(p, extra_event_probability(ts + timedelta(days=7)))
