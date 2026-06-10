"""Read-only MySQL metadata access for real ClickHouse feature catalogs."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pymysql
from pymysql.cursors import DictCursor

from app.core.config import MetadataMySQLSettings, get_metadata_mysql_settings


class MetadataCatalogUnavailableError(ValueError):
    pass


@dataclass(frozen=True)
class CountryBidResolution:
    country: str
    bids: tuple[str, ...]
    primary_bid: str


class MetadataCatalog:
    def __init__(self, settings: MetadataMySQLSettings | None = None):
        self.settings = settings or get_metadata_mysql_settings()

    def is_enabled(self) -> bool:
        return self.settings.is_configured

    def list_countries(self) -> list[str]:
        rows = self._query(
            """
            SELECT DISTINCT UPPER(country) AS country
            FROM business_line
            WHERE country IS NOT NULL
              AND country != ''
            ORDER BY country
            """,
            (),
        )
        return [str(row["country"]).strip().upper() for row in rows if str(row.get("country") or "").strip()]

    def resolve_country_bids(self, country: str) -> CountryBidResolution:
        normalized_country = (country or "").strip().lower()
        if not normalized_country:
            raise MetadataCatalogUnavailableError("country is required for metadata resolution")
        rows = self._query(
            """
            SELECT bid
            FROM business_line
            WHERE LOWER(country) = %s
              AND bid IS NOT NULL
              AND bid != ''
            ORDER BY bid
            """,
            (normalized_country,),
        )
        bids = tuple(str(row["bid"]).strip() for row in rows if str(row.get("bid") or "").strip())
        if not bids:
            raise MetadataCatalogUnavailableError(f"no business_line bid found for country={country}")

        monitored_bid_rows = self._query(
            f"""
            SELECT bid, COUNT(*) AS feature_count
            FROM feature_monitored
            WHERE bid IN ({','.join(['%s'] * len(bids))})
            GROUP BY bid
            ORDER BY feature_count DESC, bid ASC
            """,
            bids,
        )
        monitored_counts = {str(row["bid"]): int(row.get("feature_count") or 0) for row in monitored_bid_rows}
        primary_bid = sorted(bids, key=lambda bid: (-monitored_counts.get(bid, 0), bid))[0]
        return CountryBidResolution(country=normalized_country.upper(), bids=bids, primary_bid=primary_bid)

    def count_monitored_features(self, country: str | None = None) -> int:
        if country:
            resolution = self.resolve_country_bids(country)
            return len(self._monitored_feature_rows(resolution))
        return len(self._all_monitored_feature_names())

    def list_feature_objects(self, country: str) -> list[dict[str, Any]]:
        resolution = self.resolve_country_bids(country)
        definition_by_name = self._feature_definition_map()
        monitored_rows = self._monitored_feature_rows(resolution)

        feature_rows: list[dict[str, Any]] = []
        if monitored_rows:
            for row in monitored_rows:
                feature_name = str(row.get("feature_name") or "").strip()
                if not self._is_feature_candidate(feature_name):
                    continue
                row_bid = str(row.get("bid") or "").strip()
                feature_rows.append(
                    {
                        "feature_name": feature_name,
                        "reason": row.get("reason"),
                        "bid": row_bid,
                        "monitor_scope": "global" if not row_bid else "country",
                        **definition_by_name.get(feature_name, {}),
                    }
                )
        else:
            feature_names = self._decision_feature_names(resolution.primary_bid)
            for feature_name in feature_names:
                feature_rows.append(
                    {
                        "feature_name": feature_name,
                        "bid": resolution.primary_bid,
                        "monitor_scope": "country",
                        **definition_by_name.get(feature_name, {}),
                    }
                )

        items: list[dict[str, Any]] = []
        for index, row in enumerate(feature_rows, start=1):
            feature_name = str(row.get("feature_name") or "").strip()
            if not feature_name:
                continue
            row_bid = str(row.get("bid") or "").strip()
            description = str(row.get("description") or row.get("reason") or row.get("output_name") or "").strip()
            items.append(
                {
                    "object_id": 100000 + index,
                    "object_type": "feature",
                    "object_code": feature_name,
                    "object_name": feature_name,
                    "country": resolution.country,
                    "description": description or f"Feature {feature_name} from metadata bid={row_bid or 'GLOBAL'}",
                    "is_active": 1,
                    "bid": row_bid,
                    "monitor_scope": row.get("monitor_scope") or ("global" if not row_bid else "country"),
                    "feature_type": row.get("feature_type"),
                    "source": row.get("source"),
                }
            )
        return items

    def _monitored_feature_rows(self, resolution: CountryBidResolution) -> list[dict[str, Any]]:
        bid_values = list(resolution.bids)
        bid_placeholders = ",".join(["%s"] * len(bid_values))
        rows = self._query(
            f"""
            SELECT bid, feature_name, reason
            FROM feature_monitored
            WHERE bid IN ({bid_placeholders})
               OR bid = ''
            ORDER BY feature_name, CASE WHEN bid = '' THEN 1 ELSE 0 END, bid
            """,
            tuple(bid_values),
        )
        by_feature_name: dict[str, dict[str, Any]] = {}
        for row in rows:
            feature_name = str(row.get("feature_name") or "").strip()
            if not feature_name or not self._is_feature_candidate(feature_name):
                continue
            row_bid = str(row.get("bid") or "").strip()
            existing = by_feature_name.get(feature_name)
            if existing is None:
                by_feature_name[feature_name] = dict(row)
                continue
            existing_bid = str(existing.get("bid") or "").strip()
            if existing_bid == "" and row_bid != "":
                by_feature_name[feature_name] = dict(row)
        return [by_feature_name[name] for name in sorted(by_feature_name)]

    def _all_monitored_feature_names(self) -> list[str]:
        rows = self._query(
            """
            SELECT DISTINCT feature_name
            FROM feature_monitored
            WHERE feature_name IS NOT NULL
              AND feature_name != ''
            ORDER BY feature_name
            """,
            (),
        )
        return [
            str(row.get("feature_name") or "").strip()
            for row in rows
            if self._is_feature_candidate(str(row.get("feature_name") or "").strip())
        ]

    def _feature_definition_map(self) -> dict[str, dict[str, Any]]:
        rows = self._query(
            """
            SELECT name, type, source, output_name, description
            FROM feature_definitions
            ORDER BY name
            """,
            (),
        )
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            name = str(row.get("name") or "").strip()
            if not name or name in result:
                continue
            result[name] = {
                "feature_type": row.get("type"),
                "source": row.get("source"),
                "output_name": row.get("output_name"),
                "description": row.get("description"),
            }
        return result

    def _decision_feature_names(self, bid: str) -> list[str]:
        rows = self._query(
            """
            SELECT features
            FROM feature_lists
            WHERE bid = %s
              AND list_type = 'decision'
            """,
            (bid,),
        )
        names: set[str] = set()
        for row in rows:
            raw = row.get("features")
            if not raw:
                continue
            try:
                values = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue
            for value in values if isinstance(values, list) else []:
                feature_name = str(value or "").strip()
                if self._is_feature_candidate(feature_name):
                    names.add(feature_name)
        return sorted(names)

    def _is_feature_candidate(self, feature_name: str) -> bool:
        if not feature_name:
            return False
        if feature_name.startswith("rule__"):
            return False
        if feature_name in {"risk_score_model"}:
            return False
        return True

    def _query(self, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        if not self.settings.is_configured:
            raise MetadataCatalogUnavailableError("metadata mysql settings are not configured")
        connection = None
        try:
            connection = pymysql.connect(
                host=self.settings.host,
                port=self.settings.port,
                user=self.settings.user,
                password=self.settings.password,
                database=self.settings.database,
                cursorclass=DictCursor,
                charset="utf8mb4",
                autocommit=True,
                read_timeout=self.settings.timeout_seconds,
                write_timeout=self.settings.timeout_seconds,
                connect_timeout=self.settings.timeout_seconds,
            )
            with connection.cursor() as cursor:
                cursor.execute(sql, params)
                return list(cursor.fetchall())
        except pymysql.MySQLError as exc:
            raise MetadataCatalogUnavailableError(f"metadata mysql query failed: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()
