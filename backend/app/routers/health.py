from fastapi import APIRouter
from app.routers.common import ok

router = APIRouter()


@router.get("/health")
async def health():
    return ok({"status": "ok", "message": "风控监控中心 API running"})
