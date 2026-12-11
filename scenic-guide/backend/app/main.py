"""景区知识网关的 FastAPI 应用入口。

本文件只负责应用组装：注册 CORS、挂载各业务 Router，并把
OpenAI 兼容接口放在 /v1 下供数字人底座调用。
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, admin_auth, chat, health, openai_compat, public, session, tourism
from app.config import settings


app = FastAPI(title="Scenic Guide Omni Gateway", version="0.1.0")
# 允许本地管理后台、桌面应用（app:// 协议）和数字人前端跨端口访问网关。
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_origin_regex=r"^(app|file)://.*$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 业务接口分为：健康检查、文本/语音问答、后台管理、游客分析、游客端辅助能力。
app.include_router(health.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(admin_auth.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(tourism.router, prefix="/api")
app.include_router(public.router, prefix="/api")
app.include_router(session.router)
# OpenAI 兼容路由单独放在 /v1，数字人侧无需感知内部业务接口。
app.include_router(openai_compat.router, prefix="/v1")
