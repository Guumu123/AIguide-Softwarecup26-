from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    env: str
    omni_configured: bool
    dify_configured: bool
    omni_model: str
    storage: Literal["sqlite"] = "sqlite"
    local_documents: int = 0
    local_turns: int = 0
    # 检索缓存条目数：> 0 表示当前有可复用的 Dify 检索结果。
    retrieval_cache_entries: int = 0
    upstream_warmup: bool = False


class ChatRequest(BaseModel):
    session_id: str
    turn_id: str
    text: str = Field(min_length=1, max_length=2000)
    scenic_area: str | None = None


class Citation(BaseModel):
    content: str
    score: float | None = None
    source: str | None = None


class ChatResponse(BaseModel):
    question: str | None = None
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    retrieval_source: str = "none"
    model: str
    audio_base64: str | None = None
    audio_format: str = "pcm_s16le"
    audio_sample_rate: int = 24000


class TranscriptionResponse(BaseModel):
    text: str
    model: str
