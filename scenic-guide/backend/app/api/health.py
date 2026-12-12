"""健康检查接口。

用于启动器、管理后台和人工排障快速确认网关进程、模型配置和本地数据状态。
"""

from fastapi import APIRouter

from app.config import settings
from app.models.schemas import HealthResponse
from app.services.retrieval import cache_stats
from app.services.store import store


router = APIRouter()

# 启动预热是否已经成功；由 main 的 lifespan 在预热完成后写入。
_warmup_done = False


def mark_upstream_warmup(done: bool) -> None:
    """记录上游预热结果，供健康检查展示。"""
    global _warmup_done
    _warmup_done = done


def upstream_warmup_state() -> bool:
    """返回上游预热是否已经完成。"""
    return _warmup_done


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
        retrieval_cache_entries=cache_stats()["entries"],
        upstream_warmup=upstream_warmup_state(),
    )
