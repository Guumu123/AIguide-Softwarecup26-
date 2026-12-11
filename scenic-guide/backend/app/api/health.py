"""健康检查接口。

用于启动器、管理后台和人工排障快速确认网关进程、模型配置和本地数据状态。
"""

from fastapi import APIRouter

from app.config import settings
from app.models.schemas import HealthResponse
from app.services.store import store


router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """返回不涉及敏感信息的运行状态摘要。"""
    return HealthResponse(
        env=settings.app_env,
        omni_configured=settings.omni_configured,
        dify_configured=settings.dify_configured,
        omni_model=settings.omni_model,
        local_documents=len(store.list_documents()),
        local_turns=store.turn_count(),
    )
