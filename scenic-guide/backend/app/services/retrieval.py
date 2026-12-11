"""统一知识检索入口：Dify 优先，本地 SQLite 回退。"""

from __future__ import annotations

import logging

from app.models.schemas import Citation
from app.services.dify import dify
from app.services.store import store


logger = logging.getLogger(__name__)


async def retrieve(
    query: str,
    top_k: int = 4,
) -> tuple[list[Citation], str]:
    """检索景区知识并返回引用列表与实际来源。

    返回值中的 source 取值为 dify、local 或 none。调用方必须保留该字段，
    避免把本地回退结果误报成 Dify 检索结果。
    """
    try:
        # 首选 Dify 的混合检索和 Rerank，能处理同义表达和跨段落语义召回。
        citations = await dify.retrieve(query, top_k=top_k)
        if citations:
            return citations, "dify"
    except Exception as exc:
        logger.warning("Dify retrieval failed, falling back to local index: %s", exc)

    # Dify 不可用或返回空结果时，使用本地分块与 FAQ 关键词检索兜底。
    local_items = store.search_knowledge(query, top_k=max(top_k, 6))
    citations = [
        Citation(
            content=item["content"],
            score=item["score"],
            source=item["source"],
        )
        for item in local_items
    ]
    return citations, "local" if citations else "none"
