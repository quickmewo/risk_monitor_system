import asyncio
import pytest
import pytest_asyncio
import sys
import os
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_TEST_DB_DIR = tempfile.TemporaryDirectory(prefix="rm_monitor_pytest_")
_TEST_DB_PATH = Path(_TEST_DB_DIR.name) / "test.db"
os.environ.setdefault("RM_MONITOR_DATABASE_URL", f"sqlite+aiosqlite:///{_TEST_DB_PATH}")


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session", autouse=True)
async def seed_database():
    """Run seed before all tests."""
    from seed.seed_data import run_seed
    from seed.seed_feature_distribution import seed_feature_distribution
    from seed.calculate_feature_missing_rate_metrics import calculate_feature_missing_rate_metrics
    from seed.calculate_feature_psi_metrics import calculate_feature_psi_metrics
    from seed.seed_feature_extended_metrics import seed_feature_extended_metrics
    from seed.seed_feature_vif_metrics import seed_feature_vif_metrics
    from seed.seed_model_score_metrics import seed_model_score_metrics
    from seed.seed_rule_metrics import seed_rule_metrics
    from app.database import engine, AsyncSessionLocal

    await run_seed()
    async with AsyncSessionLocal() as session:
        await seed_feature_distribution(session)
        await calculate_feature_missing_rate_metrics(session)
        await calculate_feature_psi_metrics(session)
        await seed_feature_extended_metrics(session)
        await seed_feature_vif_metrics(session)
        await seed_model_score_metrics(session)
        await seed_rule_metrics(session)
    yield
    await engine.dispose()
    _TEST_DB_DIR.cleanup()
