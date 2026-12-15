"""Настройки генератора и ClickHouse. Переменные процесса имеют приоритет над .env."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .forever import LAUNCH

# При локальном запуске из generator/src используем тот же файл, что и Compose.
# В контейнер передаются только переменные окружения.
ENV_FILE = Path(__file__).resolve().parent.parent.parent.parent / ".env"


class ClickHouseSettings(BaseSettings):
    """Подключение к базе телеметрии."""

    model_config = SettingsConfigDict(
        env_prefix="CLICKHOUSE_", env_file=ENV_FILE, env_file_encoding="utf-8",
        extra="ignore", frozen=True, hide_input_in_errors=True,
    )

    host: str = Field(default="localhost", min_length=1)
    port: int = Field(default=8123, ge=1, le=65535)
    database: str = Field(default="analytics", min_length=1)
    user: str = Field(default="default", min_length=1)
    password: str = Field(default="", repr=False)


class GeneratorSettings(BaseSettings):
    """Параметры исторической загрузки, живого потока и HTTP-управления."""

    model_config = SettingsConfigDict(
        env_prefix="GENERATOR_", env_file=ENV_FILE, env_file_encoding="utf-8",
        extra="ignore", frozen=True, allow_inf_nan=False,
    )

    player_count: int = Field(default=120, ge=1, le=2**32 - 1)
    batch_size: int = Field(default=1000, ge=1, le=10000)
    backfill_start: datetime = LAUNCH
    backfill_step_seconds: float = Field(default=60, ge=0.001)
    realtime_step_seconds: float = Field(default=1, ge=0.001)
    realtime_batch_size: int = Field(default=5, ge=1, le=10000)
    retry_max_attempts: int = Field(default=5, ge=1)
    retry_base_delay_seconds: float = Field(default=1, gt=0)
    retry_max_delay_seconds: float = Field(default=30, gt=0)
    retry_backoff_factor: float = Field(default=2, ge=1)
    seed: int = 42
    seasonal_volume: bool = False
    anomaly_probability: float = Field(default=0.02, ge=0, le=1)
    anomaly_strength: int = Field(default=50, ge=2, le=1000)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    control_host: str = Field(default="127.0.0.1", min_length=1)
    control_port: int = Field(default=0, ge=0, le=65535, description="0 отключает HTTP")

    @model_validator(mode="after")
    def validate_retry(self) -> "GeneratorSettings":
        if self.retry_base_delay_seconds > self.retry_max_delay_seconds:
            raise ValueError("Начальная пауза не должна превышать максимальную")
        return self

    @field_validator("backfill_start")
    @classmethod
    def normalize_start(cls, value: datetime) -> datetime:
        """Время без часового пояса считаем заданным в UTC."""
        value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        if value < LAUNCH:
            raise ValueError("История Forever начинается 4 ноября 2026 в 23:00 UTC")
        if value.microsecond % 1000:
            raise ValueError("ClickHouse хранит время события с точностью до миллисекунд")
        return value

    @field_validator("backfill_step_seconds", "realtime_step_seconds")
    @classmethod
    def validate_step(cls, value: float) -> float:
        """Шаг должен сохраняться в DateTime64(3) без потери точности."""
        if round(value * 1000) / 1000 != value:
            raise ValueError("Шаг должен быть кратен одной миллисекунде")
        return value

    @property
    def history_step(self) -> timedelta:
        return timedelta(seconds=self.backfill_step_seconds)

    @property
    def live_step(self) -> timedelta:
        return timedelta(seconds=self.realtime_step_seconds)


@dataclass(frozen=True, slots=True)
class Settings:
    """Общая конфигурация процесса."""

    generator: GeneratorSettings
    clickhouse: ClickHouseSettings


@lru_cache
def get_settings() -> Settings:
    """Загрузить настройки один раз при запуске."""
    return Settings(generator=GeneratorSettings(), clickhouse=ClickHouseSettings())
