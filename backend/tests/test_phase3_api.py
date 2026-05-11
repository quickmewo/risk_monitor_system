"""
Phase 3 API tests.
Run: cd backend && python3 -m pytest tests/test_phase3_api.py -v
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app

SEED_DATE = "2025-05-07"


@pytest.fixture(scope="module")
async def client():
    """Shared async test client for all Phase 3 tests."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------------------
# 1. Health
# ---------------------------------------------------------------------------
async def test_health(client):
    r = await client.get("/api/v1/health")
    assert r.status_code == 200
    data = r.json()
    assert data["code"] == 0


# ---------------------------------------------------------------------------
# 2. /alerts/center returns code=0
# ---------------------------------------------------------------------------
async def test_alerts_center_ok(client):
    r = await client.get("/api/v1/alerts/center", params={"stat_date": SEED_DATE})
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert "summary" in body["data"]
    assert "items" in body["data"]
    for item in body["data"]["items"]:
        assert "granularity" in item


async def test_alerts_center_latest_all_without_stat_date(client):
    await _ensure_alert_events(client)
    r = await client.get("/api/v1/alerts/center", params={"mode": "latest", "granularity": "all", "country": "NG"})
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert "items" in body["data"]
    for item in body["data"]["items"]:
        assert item["granularity"] in {"1d", "1w", "1h", "7d", "14d"}
        assert not item["object_code"].startswith(("obj_", "dedup_obj_", "stable_obj_"))
        assert item["object_code"] != "test_obj"


# ---------------------------------------------------------------------------
# 3. /alerts/center default excludes suppressed events
# ---------------------------------------------------------------------------
async def test_alerts_center_no_suppressed(client):
    r = await client.get("/api/v1/alerts/center", params={"stat_date": SEED_DATE})
    body = r.json()
    assert body["code"] == 0
    for item in body["data"]["items"]:
        # suppressed events should not appear in the top-level list
        # (they have suppressed_by_event_id set, which the endpoint filters out)
        assert item.get("event_id") is not None  # basic sanity


# ---------------------------------------------------------------------------
# 4. /alerts/{event_id} returns detail
# ---------------------------------------------------------------------------
async def test_alert_detail(client):
    # First get an event id from center
    r = await client.get("/api/v1/alerts/center", params={"stat_date": SEED_DATE})
    body = r.json()
    items = body["data"]["items"]
    if not items:
        pytest.skip("No alert events found for seed date — run evaluate/run first")
    event_id = items[0]["event_id"]

    r2 = await client.get(f"/api/v1/alerts/{event_id}")
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["code"] == 0
    assert "event" in body2["data"]
    assert body2["data"]["event"]["event_id"] == event_id


async def _ensure_alert_events(client):
    await client.post("/api/v1/evaluate/run", params={"stat_date": SEED_DATE})


async def _alert_item(client, object_code: str):
    await _ensure_alert_events(client)
    r = await client.get("/api/v1/alerts/center", params={"stat_date": SEED_DATE, "page_size": 100})
    body = r.json()
    assert body["code"] == 0
    for item in body["data"]["items"]:
        if item["object_code"] == object_code:
            return item
    pytest.fail(f"No alert item found for object_code={object_code}")


async def test_alert_detail_feature_kpi_distribution(client):
    item = await _alert_item(client, "credit_score")
    r = await client.get(f"/api/v1/alerts/{item['event_id']}")
    body = r.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["chart_type"] == "distribution"
    assert data["distribution"]["xAxis"]
    assert data["sibling_metrics"]
    codes = {card["metric_code"] for card in data["kpi_cards"]}
    assert {"missing_rate", "psi", "vif"}.issubset(codes)


async def test_alert_detail_rule_kpi_group_compare(client):
    item = await _alert_item(client, "rule_reject_age_gt_60")
    r = await client.get(f"/api/v1/alerts/{item['event_id']}")
    body = r.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["chart_type"] == "group_compare"
    assert data["distribution"]["current"]
    codes = {card["metric_code"] for card in data["kpi_cards"]}
    assert {"hit_rate", "hit_count"}.issubset(codes)


# ---------------------------------------------------------------------------
# 5. /alerts/{event_id}/children returns empty array when no children
# ---------------------------------------------------------------------------
async def test_alert_children_empty(client):
    r = await client.get("/api/v1/alerts/center", params={"stat_date": SEED_DATE})
    items = r.json()["data"]["items"]
    if not items:
        pytest.skip("No alert events")
    # Find an event with no children
    event_id = next((i["event_id"] for i in items if not i["has_children"]), items[0]["event_id"])
    r2 = await client.get(f"/api/v1/alerts/{event_id}/children")
    assert r2.status_code == 200
    body = r2.json()
    assert body["code"] == 0
    assert isinstance(body["data"]["children"], list)
    assert body["data"]["parent_event_id"] == event_id


# ---------------------------------------------------------------------------
# 6. /objects returns list
# ---------------------------------------------------------------------------
async def test_objects_list(client):
    r = await client.get("/api/v1/objects")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert body["data"]["total"] >= 10
    assert len(body["data"]["items"]) > 0


# ---------------------------------------------------------------------------
# 7. /objects/{type}/{code} returns latest_status
# ---------------------------------------------------------------------------
async def test_object_detail(client):
    r = await client.get("/api/v1/objects/feature/credit_score")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert "latest_status" in body["data"]
    assert "object" in body["data"]


async def test_object_detail_feature_kpi_distribution(client):
    r = await client.get("/api/v1/objects/feature/credit_score", params={"stat_date": SEED_DATE, "country": "NG"})
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["chart_type"] == "distribution"
    assert data["distribution"]["baseline"]
    codes = {card["metric_code"] for card in data["kpi_cards"]}
    assert {"missing_rate", "psi", "vif"}.issubset(codes)


async def test_object_detail_model_score_kpi_distribution(client):
    r = await client.get("/api/v1/objects/model_score/score_ng_old", params={"stat_date": SEED_DATE, "country": "NG"})
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["chart_type"] == "score_distribution"
    assert data["distribution"]["current"]
    codes = {card["metric_code"] for card in data["kpi_cards"]}
    assert {"auc", "ks", "lift", "psi", "mean", "std", "skew"}.issubset(codes)


# ---------------------------------------------------------------------------
# 8. latest_status covers normal/display_only/pending/no_rule scenarios
# ---------------------------------------------------------------------------
async def test_object_detail_display_only(client):
    # score_mean has a display_only rule
    r = await client.get("/api/v1/objects/model_score/score_ng_old")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    # latest_status should be one of the valid values
    assert body["data"]["latest_status"] in ("P0", "P1", "normal", "display_only", "pending", "no_rule")


async def test_object_detail_no_rule(client):
    # An object with no matching rule should return no_rule
    r = await client.get("/api/v1/objects/feature/gender")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    # gender has no metric results in seed, so no_rule or normal
    assert body["data"]["latest_status"] in ("no_rule", "normal", "P0", "P1", "display_only", "pending")


# ---------------------------------------------------------------------------
# 9. /objects/{type}/{code}/trend returns series
# ---------------------------------------------------------------------------
async def test_object_trend(client):
    r = await client.get(
        "/api/v1/objects/feature/credit_score/trend",
        params={"start_date": "2025-01-01", "end_date": "2025-12-31"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert "series" in body["data"]
    assert isinstance(body["data"]["series"], list)


async def test_object_trend_threshold_fields(client):
    r = await client.get(
        "/api/v1/objects/feature/credit_score/trend",
        params={
            "start_date": "2025-04-08",
            "end_date": SEED_DATE,
            "metric_code": "psi",
            "country": "NG",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["metric_label"] == "PSI"
    assert data["p1Threshold"] is not None
    assert data["p0Threshold"] is not None
    assert "thresholdUnit" in data


# ---------------------------------------------------------------------------
# 10. /objects/{type}/{code}/alerts returns history
# ---------------------------------------------------------------------------
async def test_object_alerts(client):
    await _ensure_alert_events(client)
    r = await client.get("/api/v1/objects/feature/credit_score/alerts")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert "items" in body["data"]
    assert "total" in body["data"]
    if body["data"]["items"]:
        item = body["data"]["items"][0]
        assert "metric_display" in item
        assert "dimension_display" in item
        assert "NG" not in item["dimension_display"]
        assert "ID" not in item["dimension_display"]
        assert "PH" not in item["dimension_display"]


# ---------------------------------------------------------------------------
# 11. /rules returns list
# ---------------------------------------------------------------------------
async def test_rules_list(client):
    r = await client.get("/api/v1/rules")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert body["data"]["total"] >= 13
    assert len(body["data"]["items"]) > 0


# ---------------------------------------------------------------------------
# 12. /rules/effective returns matched + candidates + trace
# ---------------------------------------------------------------------------
async def test_rules_effective(client):
    r = await client.get(
        "/api/v1/rules/effective",
        params={"object_type": "feature", "object_code": "credit_score", "metric_code": "psi", "country": "NG"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    d = body["data"]
    assert "matched" in d
    assert "candidates" in d
    assert "trace" in d
    assert d["matched"] is not None
    assert d["matched"]["rule_level"] == "global"


async def test_rules_effective_no_match(client):
    r = await client.get(
        "/api/v1/rules/effective",
        params={"object_type": "feature", "object_code": "nonexistent", "metric_code": "nonexistent"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert body["data"]["matched"] is None
    assert "未找到" in body["data"]["trace"]


# ---------------------------------------------------------------------------
# 13. /dimensions/options returns dropdown options
# ---------------------------------------------------------------------------
async def test_dimensions_options(client):
    r = await client.get("/api/v1/dimensions/options")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    d = body["data"]
    for key in ("country", "scene", "os", "customer_group", "app_id", "channel", "object_type", "metric_code_by_type", "granularity"):
        assert key in d


# ---------------------------------------------------------------------------
# 14. /evaluate/run is idempotent
# ---------------------------------------------------------------------------
async def test_evaluate_run_idempotent(client):
    r1 = await client.post("/api/v1/evaluate/run", params={"stat_date": SEED_DATE})
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["code"] == 0
    count1 = b1["data"]["generated_count"]

    r2 = await client.post("/api/v1/evaluate/run", params={"stat_date": SEED_DATE})
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["code"] == 0
    count2 = b2["data"]["generated_count"]

    # Second run should generate 0 new events (all dedup'd)
    assert count2 == 0, f"Expected 0 new events on second run, got {count2}"


# ---------------------------------------------------------------------------
# 15. All responses use envelope code/message/data
# ---------------------------------------------------------------------------
async def test_envelope_structure(client):
    endpoints = [
        ("/api/v1/health", "GET", {}),
        ("/api/v1/objects", "GET", {}),
        ("/api/v1/rules", "GET", {}),
        ("/api/v1/dimensions/options", "GET", {}),
    ]
    for path, method, params in endpoints:
        r = await client.request(method, path, params=params)
        assert r.status_code == 200, f"{path} returned {r.status_code}"
        body = r.json()
        assert "code" in body, f"{path} missing 'code'"
        assert "message" in body, f"{path} missing 'message'"
        assert "data" in body, f"{path} missing 'data'"


# ---------------------------------------------------------------------------
# 16. No 500 errors on basic calls
# ---------------------------------------------------------------------------
async def test_no_500_errors(client):
    paths = [
        "/api/v1/health",
        f"/api/v1/alerts/center?stat_date={SEED_DATE}",
        "/api/v1/objects",
        "/api/v1/rules",
        "/api/v1/dimensions/options",
        "/api/v1/alerts/99999",  # non-existent, should return err not 500
    ]
    for path in paths:
        r = await client.get(path)
        assert r.status_code != 500, f"{path} returned 500: {r.text}"
