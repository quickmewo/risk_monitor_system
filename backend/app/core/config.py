"""Application configuration loaded from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _bool_env(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return int(value)


@dataclass(frozen=True)
class AlertSchedulerSettings:
    enabled: bool
    interval_seconds: int


@dataclass(frozen=True)
class ClickHouseSettings:
    host: str
    port: int
    database: str
    user: str
    password: str
    secure: bool
    timeout_seconds: int

    @property
    def base_url(self) -> str:
        scheme = "https" if self.secure else "http"
        return f"{scheme}://{self.host}:{self.port}/"


@dataclass(frozen=True)
class MetadataMySQLSettings:
    host: str
    port: int
    database: str
    user: str
    password: str
    timeout_seconds: int

    @property
    def is_configured(self) -> bool:
        return bool(self.host and self.database and self.user)


def get_alert_scheduler_settings() -> AlertSchedulerSettings:
    return AlertSchedulerSettings(
        enabled=_bool_env("ENABLE_HOURLY_MISSING_RATE_ALERTS", False),
        interval_seconds=_int_env("HOURLY_MISSING_RATE_ALERT_INTERVAL_SECONDS", 3600),
    )


def get_clickhouse_settings() -> ClickHouseSettings:
    return ClickHouseSettings(
        host=os.getenv("CLICKHOUSE_HOST", "127.0.0.1"),
        port=_int_env("CLICKHOUSE_PORT", 8123),
        database=os.getenv("CLICKHOUSE_DATABASE", "udp"),
        user=os.getenv("CLICKHOUSE_USER", "default"),
        password=os.getenv("CLICKHOUSE_PASSWORD", ""),
        secure=_bool_env("CLICKHOUSE_SECURE", False),
        timeout_seconds=_int_env("CLICKHOUSE_TIMEOUT_SECONDS", 5),
    )


def get_metadata_mysql_settings() -> MetadataMySQLSettings:
    return MetadataMySQLSettings(
        host=os.getenv("METADATA_MYSQL_HOST", ""),
        port=_int_env("METADATA_MYSQL_PORT", 3306),
        database=os.getenv("METADATA_MYSQL_DATABASE", ""),
        user=os.getenv("METADATA_MYSQL_USER", ""),
        password=os.getenv("METADATA_MYSQL_PASSWORD", ""),
        timeout_seconds=_int_env("METADATA_MYSQL_TIMEOUT_SECONDS", 5),
    )
