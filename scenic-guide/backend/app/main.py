from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, chat, health, openai_compat, public, session, tourism
from app.config import settings


app = FastAPI(title="Scenic Guide Omni Gateway", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(tourism.router, prefix="/api")
app.include_router(public.router, prefix="/api")
app.include_router(session.router)
app.include_router(openai_compat.router, prefix="/v1")
