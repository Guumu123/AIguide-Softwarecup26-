from __future__ import annotations

from pydantic import BaseModel, Field


class RouteRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=64)
    interests: list[str] = Field(default_factory=list, max_length=8)
    available_minutes: int = Field(default=180, ge=60, le=480)
    companions: str = Field(default="general", max_length=32)


class FeedbackRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    turn_id: str | None = Field(default=None, max_length=64)
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)
