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
