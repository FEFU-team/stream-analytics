"""Ограниченные повторы временных ошибок хранилища с прерываемой паузой."""

import logging
import random
from collections.abc import Callable
from threading import Event
from typing import TypeVar

T = TypeVar("T")


class RetryError(RuntimeError):
    """Последняя ошибка доступна через __cause__."""


class RetryPolicy:
    def __init__(self, stop: Event, errors: tuple[type[Exception], ...] = (OSError,), *,
                 max_attempts: int = 5, base_delay: float = 1, max_delay: float = 30,
                 backoff_factor: float = 2, jitter: float = 0) -> None:
        if not (max_attempts >= 1 and 0 < base_delay <= max_delay and backoff_factor >= 1
                and 0 <= jitter < 1):
            raise ValueError("Некорректные параметры повторных попыток")
        self.stop = stop
        self.errors = errors
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.factor = backoff_factor
        self.jitter = jitter

    def call(self, operation: Callable[[], T]) -> T:
        delay = self.base_delay
        for attempt in range(1, self.max_attempts + 1):
            if self.stop.is_set():
                raise InterruptedError
            try:
                return operation()
            except self.errors as exc:
                if self.stop.is_set():
                    raise InterruptedError from exc
                if attempt == self.max_attempts:
                    raise RetryError(f"Хранилище недоступно после {attempt} попыток") from exc
                pause = min(self.max_delay, delay * (1 + random.uniform(-self.jitter, self.jitter)))
                logging.warning("Storage error %s, attempt %d/%d, retry in %.2fs",
                                type(exc).__name__, attempt, self.max_attempts, pause)
                self.stop.wait(pause)
                delay = min(self.max_delay, self.factor * delay)
