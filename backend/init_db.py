"""
Standalone script to initialize the database and create all tables.
Run from the backend directory: python init_db.py
"""
import asyncio
import sys
import os

# Ensure the app package is importable when running from backend/
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.database import engine, Base
from app.services.feature_distribution_snapshot_service import ensure_feature_distribution_snapshot_schema
# Import models so their metadata is registered with Base
import app.models  # noqa: F401


async def init_db():
    print("Initializing database...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_feature_distribution_snapshot_schema()
    print("Tables created successfully:")
    for table_name in Base.metadata.tables:
        print(f"  - {table_name}")
    print("Database initialization complete.")


if __name__ == "__main__":
    asyncio.run(init_db())
