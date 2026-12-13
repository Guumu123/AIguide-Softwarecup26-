"""网关运行配置。

集中读取 .env 中的 SQLite、Dify、Qwen3-Omni、音频限制和 CORS 配置，
并通过 omni_configured/dify_configured 属性决定健康检查和降级分支。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def _csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """应用运行参数，默认值保证无外部服务时仍可本地演示。"""

    app_env: str = os.getenv("APP_ENV", "development")
    database_url: str = os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://guide:guide@localhost:5432/guide"
    )
    guide_db_path: str = (
        os.getenv("GUIDE_DB_PATH") or str(ROOT / "var" / "guide.db")
    )
    tourism_db_path: str = (
        os.getenv("TOURISM_DB_PATH")
        or str(ROOT / "var" / "tourism-analysis.db")
    )
    local_knowledge_dir: Path = Path(
        os.getenv("LOCAL_KNOWLEDGE_DIR") or str(ROOT / "var" / "knowledge")
    )
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    allowed_origins: tuple[str, ...] = _csv(
        os.getenv(
            "ALLOWED_ORIGINS",
            "http://localhost:5173,http://localhost:5174,app://scenic",
        )
    )

    dashscope_api_key: str = os.getenv("DASHSCOPE_API_KEY", "")
    omni_base_url: str = os.getenv(
        "QWEN_OMNI_BASE_URL",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
    ).rstrip("/")
    omni_model: str = os.getenv("QWEN_OMNI_MODEL", "qwen3.5-omni-flash")
    omni_voice: str = os.getenv("QWEN_OMNI_VOICE", "Tina")
    omni_audio_format: str = os.getenv("QWEN_OMNI_AUDIO_FORMAT", "pcm")
    max_audio_bytes: int = int(os.getenv("MAX_AUDIO_BYTES", str(8 * 1024 * 1024)))
    # 检索结果缓存：同一问题在知识库未变更期间复用 Dify 结果，缩短首音频链路。
    retrieval_cache_ttl: float = float(os.getenv("RETRIEVAL_CACHE_TTL", "300"))
    retrieval_cache_size: int = int(os.getenv("RETRIEVAL_CACHE_SIZE", "64"))
    # 检索条数：Dify 混合检索默认只回 4 条，精确数字类问题会召回不到含该数字的片段，
    # 数字人只能回答"需要帮您确认"。8 道数字事实题实测（Dify 在线，同一提示词）：
    # top_k=4 为 0/8 通过，top_k=8 为 7/8，top_k=12 与 16 均为 8/8；
    # 其中"灵山胜境占地约 30 万平方米"需 top_k≥9 才召回得到。
    # 代价是上下文变长（每题约 3100–5500 字符），端到端首音频 P50 增加约 130 ms。
    # 实测报告见 eval/reports/eval-topk12-q8-difyup-20261213.json。
    retrieval_top_k: int = int(os.getenv("RETRIEVAL_TOP_K", "12"))
    # 启动预热：提前打通 DashScope 连接与模型路由，消除首次请求的长尾延迟。
    omni_warmup_enabled: bool = os.getenv(
        "OMNI_WARMUP_ENABLED", "1"
    ).strip().lower() not in {"0", "false", "no", "off"}

    dify_base_url: str = os.getenv(
        "DIFY_BASE_URL", "http://127.0.0.1/v1"
    ).rstrip("/")
    dify_api_key: str = os.getenv("DIFY_API_KEY", "")
    dify_dataset_id: str = os.getenv("DIFY_DATASET_ID", "")
    dify_rerank_provider: str = os.getenv(
        "DIFY_RERANK_PROVIDER", "langgenius/tongyi/tongyi"
    )
    dify_rerank_model: str = os.getenv("DIFY_RERANK_MODEL", "gte-rerank-v2")

    @property
    def omni_configured(self) -> bool:
        """是否配置了 DashScope Key。"""
        return bool(self.dashscope_api_key)

    @property
    def dify_configured(self) -> bool:
        """是否同时配置了 Dify Key 和 Dataset ID。"""
        return bool(self.dify_api_key and self.dify_dataset_id)

    @property
    def dify_rerank_configured(self) -> bool:
        """是否配置了 Rerank 供应方和模型。"""
        return bool(self.dify_rerank_provider and self.dify_rerank_model)


settings = Settings()
