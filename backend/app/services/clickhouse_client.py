"""Lightweight ClickHouse HTTP client for probe endpoints."""
from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.core.config import ClickHouseSettings, get_clickhouse_settings


class ClickHouseQueryError(RuntimeError):
    pass


class ClickHouseClient:
    def __init__(self, settings: ClickHouseSettings | None = None):
        self.settings = settings or get_clickhouse_settings()

    async def execute(self, query: str, params: dict[str, Any] | None = None) -> dict:
        return await asyncio.to_thread(self._execute_sync, query, params or {})

    def _execute_sync(self, query: str, params: dict[str, Any]) -> dict:
        url = self.settings.base_url
        query_params: dict[str, Any] = {"database": self.settings.database}
        if self.settings.user:
            query_params["user"] = self.settings.user
        if self.settings.password:
            query_params["password"] = self.settings.password
        for key, value in params.items():
            query_params[f"param_{key}"] = value
        url = f"{url}?{urlencode(query_params)}"

        request = Request(url, data=query.encode("utf-8"), method="POST")
        try:
            with urlopen(request, timeout=self.settings.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()
            raise ClickHouseQueryError(_short_error(detail or str(exc))) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ClickHouseQueryError(_short_error(str(exc))) from exc

        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ClickHouseQueryError("invalid ClickHouse JSON response") from exc


def _short_error(message: str) -> str:
    first_line = message.splitlines()[0] if message else "unknown error"
    return first_line[:300]
