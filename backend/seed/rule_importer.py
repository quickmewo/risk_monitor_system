"""
CSV/Excel importer for alert_rule_config.
Usage: python3 -m seed.rule_importer <path_to_csv_or_xlsx>
"""
import asyncio
import csv
import os
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import AsyncSessionLocal
from app.models import AlertRuleConfig
from seed.validators import validate_aggregation_hierarchy

REQUIRED_FIELDS = [
    "rule_code", "rule_level", "rule_name", "country", "object_type",
    "object_code", "metric_code", "direction", "compare_type",
    "baseline_type", "alert_enabled", "rule_status",
]

VALID_RULE_LEVELS = {"global", "country", "object"}
VALID_RULE_STATUSES = {"draft", "active", "disabled"}
VALID_DIRECTIONS = {
    "higher_abnormal", "lower_abnormal", "baseline_increase_abnormal",
    "baseline_decrease_abnormal", "baseline_both_shift_abnormal",
    "display_only", "pending"
}
VALID_COMPARE_TYPES = {"fixed_threshold", "historical_baseline"}
VALID_BASELINE_TYPES = {"not_applicable", "last_7d_avg", "last_14d_avg", "last_30d_avg"}
VALID_AGGREGATION_LEVELS = {"ALL", "app_id", "app_id+channel"}


class ImportReport:
    def __init__(self):
        self.total = 0
        self.inserted = 0
        self.updated = 0
        self.draft = 0
        self.rejected = 0
        self.errors: list[dict] = []
        self.warnings: list[dict] = []

    def add_error(self, row_num, rule_code, layer, message):
        self.errors.append({"row": row_num, "rule_code": rule_code, "layer": layer, "message": message})

    def add_warning(self, row_num, rule_code, layer, message):
        self.warnings.append({"row": row_num, "rule_code": rule_code, "layer": layer, "message": message})

    def print_report(self):
        print(f"\n{'='*60}")
        print(f"规则导入报告")
        print(f"{'='*60}")
        print(f"总行数: {self.total}")
        print(f"成功导入(active): {self.inserted + self.updated}")
        print(f"  - 新增: {self.inserted}")
        print(f"  - 更新: {self.updated}")
        print(f"降级为draft: {self.draft}")
        print(f"拒绝(L1错误): {self.rejected}")
        if self.errors:
            print(f"\nL1错误 (已拒绝):")
            for e in self.errors:
                print(f"  行{e['row']} [{e['rule_code']}] {e['layer']}: {e['message']}")
        if self.warnings:
            print(f"\nL2/L3警告 (已降级为draft):")
            for w in self.warnings:
                print(f"  行{w['row']} [{w['rule_code']}] {w['layer']}: {w['message']}")
        print(f"{'='*60}\n")


def _str(val) -> str:
    """Normalize a cell value to stripped string."""
    if val is None:
        return ""
    import math
    if isinstance(val, float) and math.isnan(val):
        return ""
    return str(val).strip()


def _float_or_none(val) -> Optional[float]:
    s = _str(val)
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def validate_l1(row: dict, row_num: int, report: ImportReport) -> bool:
    """Format/structural validation. Failures reject the row."""
    rule_code = _str(row.get("rule_code", "")) or f"<row {row_num}>"

    # Required fields present and non-empty
    for field in REQUIRED_FIELDS:
        if not _str(row.get(field, "")):
            report.add_error(row_num, rule_code, "L1", f"Required field missing or empty: {field!r}")
            report.rejected += 1
            return False

    rule_level = _str(row["rule_level"])
    rule_status = _str(row["rule_status"])
    direction = _str(row["direction"])
    compare_type = _str(row["compare_type"])
    baseline_type = _str(row["baseline_type"])
    country = _str(row["country"])
    object_code = _str(row["object_code"])

    if rule_level not in VALID_RULE_LEVELS:
        report.add_error(row_num, rule_code, "L1", f"Invalid rule_level: {rule_level!r}")
        report.rejected += 1
        return False

    if rule_status not in VALID_RULE_STATUSES:
        report.add_error(row_num, rule_code, "L1", f"Invalid rule_status: {rule_status!r}")
        report.rejected += 1
        return False

    if direction not in VALID_DIRECTIONS:
        report.add_error(row_num, rule_code, "L1", f"Invalid direction: {direction!r}")
        report.rejected += 1
        return False

    if compare_type not in VALID_COMPARE_TYPES:
        report.add_error(row_num, rule_code, "L1", f"Invalid compare_type: {compare_type!r}")
        report.rejected += 1
        return False

    if baseline_type not in VALID_BASELINE_TYPES:
        report.add_error(row_num, rule_code, "L1", f"Invalid baseline_type: {baseline_type!r}")
        report.rejected += 1
        return False

    # rule_level constraints
    if rule_level == "global":
        if country != "ALL":
            report.add_error(row_num, rule_code, "L1", f"rule_level=global requires country=ALL, got {country!r}")
            report.rejected += 1
            return False
        if object_code != "ALL":
            report.add_error(row_num, rule_code, "L1", f"rule_level=global requires object_code=ALL, got {object_code!r}")
            report.rejected += 1
            return False

    elif rule_level == "country":
        if country == "ALL":
            report.add_error(row_num, rule_code, "L1", f"rule_level=country requires country!=ALL")
            report.rejected += 1
            return False
        if object_code != "ALL":
            report.add_error(row_num, rule_code, "L1", f"rule_level=country requires object_code=ALL, got {object_code!r}")
            report.rejected += 1
            return False

    elif rule_level == "object":
        if object_code == "ALL":
            report.add_error(row_num, rule_code, "L1", f"rule_level=object requires object_code!=ALL")
            report.rejected += 1
            return False

    # aggregation_hierarchy (optional field)
    agg_hier = _str(row.get("aggregation_hierarchy", ""))
    if agg_hier:
        ok, err = validate_aggregation_hierarchy(agg_hier)
        if not ok:
            report.add_error(row_num, rule_code, "L1", f"Invalid aggregation_hierarchy: {err}")
            report.rejected += 1
            return False

    return True


def validate_l2(row: dict, row_num: int, report: ImportReport) -> bool:
    """Semantic validation. Failures downgrade to draft."""
    rule_code = _str(row.get("rule_code", ""))
    direction = _str(row["direction"])
    compare_type = _str(row["compare_type"])
    baseline_type = _str(row["baseline_type"])
    p1 = _float_or_none(row.get("p1_threshold"))
    p0 = _float_or_none(row.get("p0_threshold"))
    has_warning = False

    # Threshold presence check
    if direction not in {"display_only", "pending"}:
        if p1 is None:
            report.add_warning(row_num, rule_code, "L2", "p1_threshold is required for non-display/pending directions")
            has_warning = True
        if p0 is None:
            report.add_warning(row_num, rule_code, "L2", "p0_threshold is required for non-display/pending directions")
            has_warning = True

    # Threshold ordering
    if p1 is not None and p0 is not None:
        if direction in {"higher_abnormal", "baseline_increase_abnormal", "baseline_both_shift_abnormal", "baseline_decrease_abnormal"}:
            if p0 <= p1:
                report.add_warning(row_num, rule_code, "L2",
                    f"For direction={direction!r}, p0 should be > p1 (p0={p0}, p1={p1})")
                has_warning = True
        elif direction == "lower_abnormal":
            if p0 >= p1:
                report.add_warning(row_num, rule_code, "L2",
                    f"For direction=lower_abnormal, p0 should be < p1 (p0={p0}, p1={p1})")
                has_warning = True

    # compare_type / baseline_type consistency
    if compare_type == "fixed_threshold" and baseline_type != "not_applicable":
        report.add_warning(row_num, rule_code, "L2",
            f"compare_type=fixed_threshold requires baseline_type=not_applicable, got {baseline_type!r}")
        has_warning = True

    if compare_type == "historical_baseline" and baseline_type not in {"last_7d_avg", "last_14d_avg", "last_30d_avg"}:
        report.add_warning(row_num, rule_code, "L2",
            f"compare_type=historical_baseline requires a valid baseline_type, got {baseline_type!r}")
        has_warning = True

    return not has_warning


def validate_l3(rows: list[dict], report: ImportReport) -> list[dict]:
    """Cross-row validation. Failures downgrade to draft."""
    seen_codes: dict[str, int] = {}
    seen_composite: dict[tuple, int] = {}
    valid_rows = []

    for i, row in enumerate(rows):
        row_num = row.get("_row_num", i + 2)
        rule_code = _str(row.get("rule_code", ""))
        has_warning = False

        # Duplicate rule_code
        if rule_code in seen_codes:
            report.add_warning(row_num, rule_code, "L3",
                f"Duplicate rule_code (first seen at row {seen_codes[rule_code]})")
            has_warning = True
        else:
            seen_codes[rule_code] = row_num

        # Duplicate composite key
        composite = (
            _str(row.get("object_type", "")),
            _str(row.get("object_code", "")),
            _str(row.get("metric_code", "")),
            _str(row.get("country", "")),
            _str(row.get("analysis_scope_expr", "ALL")),
            _str(row.get("rule_level", "")),
        )
        if composite in seen_composite:
            report.add_warning(row_num, rule_code, "L3",
                f"Duplicate composite key (object_type, object_code, metric_code, country, analysis_scope_expr, rule_level) "
                f"first seen at row {seen_composite[composite]}")
            has_warning = True
        else:
            seen_composite[composite] = row_num

        if has_warning:
            row["_downgrade_draft"] = True
            # Duplicate rows are excluded from the returned list (first occurrence wins)
            continue
        valid_rows.append(row)

    return valid_rows


def _load_file(file_path: str) -> list[dict]:
    """Load CSV or Excel file into list of dicts."""
    p = Path(file_path)
    if p.suffix.lower() in {".xlsx", ".xls"}:
        df = pd.read_excel(file_path, dtype=str)
    else:
        df = pd.read_csv(file_path, dtype=str)
    df = df.fillna("")
    return df.to_dict(orient="records")


async def _upsert_rule(session: AsyncSession, row: dict, report: ImportReport, row_num: int):
    """Insert or update a rule in the DB."""
    rule_code = _str(row.get("rule_code", ""))
    result = await session.execute(
        select(AlertRuleConfig).where(AlertRuleConfig.rule_code == rule_code)
    )
    existing = result.scalar_one_or_none()

    rule_status = _str(row.get("rule_status", "active"))
    if row.get("_downgrade_draft"):
        rule_status = "draft"
        report.draft += 1
    
    p1 = _float_or_none(row.get("p1_threshold"))
    p0 = _float_or_none(row.get("p0_threshold"))
    threshold_unit = _str(row.get("threshold_unit")) or None

    if existing:
        existing.rule_name = _str(row.get("rule_name", ""))
        existing.rule_level = _str(row["rule_level"])
        existing.rule_status = rule_status
        existing.alert_enabled = int(_str(row.get("alert_enabled", "1")) or "1")
        existing.object_type = _str(row["object_type"])
        existing.object_code = _str(row["object_code"])
        existing.metric_code = _str(row["metric_code"])
        existing.country = _str(row["country"])
        existing.analysis_scope_expr = _str(row.get("analysis_scope_expr", "ALL")) or "ALL"
        existing.aggregation_hierarchy = _str(row.get("aggregation_hierarchy")) or None
        existing.direction = _str(row["direction"])
        existing.compare_type = _str(row["compare_type"])
        existing.baseline_type = _str(row["baseline_type"])
        existing.p1_threshold = p1
        existing.p0_threshold = p0
        existing.threshold_unit = threshold_unit
        existing.remark = _str(row.get("remark")) or None
        existing.version = (existing.version or 1) + 1
        report.updated += 1
    else:
        obj = AlertRuleConfig(
            rule_id=f"RULE_{rule_code}",
            rule_code=rule_code,
            rule_name=_str(row.get("rule_name", "")),
            rule_level=_str(row["rule_level"]),
            rule_status=rule_status,
            alert_enabled=int(_str(row.get("alert_enabled", "1")) or "1"),
            object_type=_str(row["object_type"]),
            object_code=_str(row["object_code"]),
            metric_code=_str(row["metric_code"]),
            country=_str(row["country"]),
            analysis_scope_expr=_str(row.get("analysis_scope_expr", "ALL")) or "ALL",
            aggregation_hierarchy=_str(row.get("aggregation_hierarchy")) or None,
            direction=_str(row["direction"]),
            compare_type=_str(row["compare_type"]),
            baseline_type=_str(row["baseline_type"]),
            p1_threshold=p1,
            p0_threshold=p0,
            threshold_unit=threshold_unit,
            remark=_str(row.get("remark")) or None,
            version=1,
        )
        session.add(obj)
        if rule_status != "draft":
            report.inserted += 1


async def _run_import(file_path: str) -> ImportReport:
    report = ImportReport()
    rows = _load_file(file_path)
    report.total = len(rows)

    # Tag rows with row numbers
    for i, row in enumerate(rows):
        row["_row_num"] = i + 2  # 1-indexed, header is row 1

    # L1 validation
    l1_passed = []
    for row in rows:
        if validate_l1(row, row["_row_num"], report):
            l1_passed.append(row)

    # L2 validation
    l2_passed = []
    for row in l1_passed:
        if not validate_l2(row, row["_row_num"], report):
            row["_downgrade_draft"] = True
        l2_passed.append(row)

    # L3 validation
    final_rows = validate_l3(l2_passed, report)

    # DB upsert
    async with AsyncSessionLocal() as session:
        for row in final_rows:
            await _upsert_rule(session, row, report, row["_row_num"])
        await session.commit()

    return report


def import_rules(file_path: str) -> ImportReport:
    """Main entry point. Returns ImportReport."""
    return asyncio.run(_run_import(file_path))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 -m seed.rule_importer <path_to_csv_or_xlsx>")
        sys.exit(1)
    report = import_rules(sys.argv[1])
    report.print_report()
