import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Event

from generator.config import GeneratorSettings
from generator.control import GeneratorStatus
from generator.generation.combat import BatchGenerator
from generator.repository.base import Repository, event_batches
from generator.retry import RetryPolicy


def utc_now() -> datetime:
    return datetime.now(UTC)


class GeneratorService:
    def __init__(self, *, settings: GeneratorSettings, batch_generator: BatchGenerator,
                 repository: Repository, retry: RetryPolicy, stop_event: Event,
                 status: GeneratorStatus, clock: Callable[[], datetime] = utc_now):
        self.settings = settings
        self.generator = batch_generator
        self.repository = repository
        self.retry = retry
        self.stop = stop_event
        self.status = status
        self.clock = clock

    def _initialize(self) -> datetime:
        self.retry.call(self.repository.ensure_schema)
        self.retry.call(lambda: self.repository.upsert_players(self.generator.players))
        last = self.retry.call(self.repository.max_timestamp)
        if last is not None and last >= self.settings.backfill_start:
            return last + self.settings.history_step
        return self.settings.backfill_start

    def _write(self, start: datetime, count: int, step: timedelta) -> datetime:
        batch = self.generator.generate_sequence(start, count, step)
        # В сезонном режиме за один интервал возможны два события.
        for chunk in event_batches(batch, self.status.batch_size):
            self.retry.call(lambda rows=chunk: self.repository.insert_events(rows))
        # Advance across missing events even when the entire batch was skipped.
        latest = start + (count - 1) * step
        logging.info("Inserted %d events through %s", len(batch), latest)
        return latest

    def _backfill(self, ts: datetime, *, once: bool = False) -> datetime:
        cutoff = self.clock()
        step = self.settings.history_step
        span = max(cutoff - self.settings.backfill_start, timedelta(seconds=1))
        while ts <= cutoff and not self.stop.is_set():
            count = min(self.status.batch_size, (cutoff - ts) // step + 1)
            latest = self._write(ts, count, step)
            ts = latest + step
            progress = min(100, 100 * (ts - self.settings.backfill_start) / span)
            self.status.update(mode="backfill", current_timestamp=latest, progress_pct=progress)
            if once:
                break
        return ts

    def _run_realtime(self, ts: datetime) -> None:
        step = self.settings.live_step
        while not self.stop.is_set():
            delay = (ts - self.clock()).total_seconds()
            if delay > 0 and self.stop.wait(delay):
                return
            self._write(ts, 1, step)
            self.status.update(mode="realtime", current_timestamp=ts, progress_pct=100)
            ts += step
            self.stop.wait(step.total_seconds())

    def run_once(self) -> None:
        self._backfill(self._initialize(), once=True)

    def run(self) -> None:
        self._run_realtime(self._backfill(self._initialize()))
