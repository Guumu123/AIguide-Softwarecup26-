"""景区知识网关的 FastAPI 应用入口。

本文件只负责应用组装：注册 CORS、挂载各业务 Router，并把
OpenAI 兼容接口放在 /v1 下供数字人底座调用。
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, admin_auth, chat, health, openai_compat, public, session, tourism
from app.api.health import mark_upstream_warmup
from app.config import settings
from app.services.dify import dify
from app.services.http_client import close_clients
from app.services.omni import omni


logger = logging.getLogger(__name__)


async def _warmup_upstream() -> None:
    """后台预热 DashScope，消除首次真实问答的冷启动长尾。"""
    if not settings.omni_warmup_enabled or not omni.api_key:
        logger.info("upstream warmup skipped")
        return
    started = asyncio.get_running_loop().time()
    ok = await omni.warmup()
    mark_upstream_warmup(ok)
    logger.info(
        "upstream warmup %s in %.0f ms",
        "ok" if ok else "failed",
        (asyncio.get_running_loop().time() - started) * 1000,
    )
    # 方案 09 §5.5：知识代理侧同样预热一次，避免首轮检索再吃一次冷启动。
    if settings.dify_configured:
        dify_ok = await dify.warmup()
        logger.info("dify warmup %s", "ok" if dify_ok else "failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时预热上游连接，退出时释放复用的长连接。"""
    # uvicorn 只配置自己的 logger，应用 logger 走 root；不显式配置的话
    # 阶段埋点的 INFO 记录没有 handler，会被直接丢弃。
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    task = asyncio.create_task(_warmup_upstream())
    try:
        yield
    finally:
        task.cancel()
        await close_clients()


app = FastAPI(title="Scenic Guide Omni Gateway", version="0.1.0", lifespan=lifespan)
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
