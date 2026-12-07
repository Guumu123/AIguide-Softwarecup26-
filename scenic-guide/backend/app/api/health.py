from fastapi import APIRouter

from app.config import settings
from app.models.schemas import HealthResponse
from app.services.store import store


router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        env=settings.app_env,
        omni_configured=settings.omni_configured,
        dify_configured=settings.dify_configured,
        omni_model=settings.omni_model,
        local_documents=len(store.list_documents()),
        local_turns=store.turn_count(),
    )
