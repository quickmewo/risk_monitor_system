from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.routers import health
from app.routers.alerts import router as alerts_router
from app.routers.objects import router as objects_router
from app.routers.rules import router as rules_router
from app.routers.misc import router as misc_router
from app.routers.clickhouse_probe import router as clickhouse_probe_router
from app.routers.clickhouse_alerts import router as clickhouse_alerts_router
from app.database import engine, Base
from app.services.feature_distribution_snapshot_service import ensure_feature_distribution_snapshot_schema


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_feature_distribution_snapshot_schema()
    yield


app = FastAPI(
    title="风控监控中心 API",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_origin_regex="http://.*:5173",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PREFIX = "/api/v1"
app.include_router(health.router, prefix=PREFIX)
app.include_router(alerts_router, prefix=PREFIX)
app.include_router(objects_router, prefix=PREFIX)
app.include_router(rules_router, prefix=PREFIX)
app.include_router(misc_router, prefix=PREFIX)
app.include_router(clickhouse_probe_router, prefix=PREFIX)
app.include_router(clickhouse_alerts_router, prefix=PREFIX)
