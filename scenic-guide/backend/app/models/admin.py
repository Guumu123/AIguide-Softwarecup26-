from __future__ import annotations

from pydantic import BaseModel, Field


class RetrieveRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=4, ge=1, le=10)


class AvatarUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    skin_id: str = Field(min_length=1, max_length=64)
    model_url: str = Field(min_length=1, max_length=500)
    preview_url: str | None = Field(default=None, max_length=500)
    voice_id: str = Field(min_length=1, max_length=50)
    voice_speed: float = Field(default=1.0, ge=0.5, le=2.0)
    speech_style: str = Field(default="story", max_length=24)
    ui_theme: str = Field(default="zen_cyan", max_length=32)
    license_note: str | None = Field(default=None, max_length=255)
    published: bool = False


class FaqUpsert(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=1, max_length=5000)
    category: str = Field(default="其他", max_length=64)
    priority: int = Field(default=0, ge=0, le=100)
    enabled: bool = True
