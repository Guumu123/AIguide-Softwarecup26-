"""统一知识检索入口：Dify 优先，本地 SQLite 回退。"""

from __future__ import annotations

import logging
import time
from collections import OrderedDict

from app.config import settings
from app.models.schemas import Citation
from app.services.dify import dify
from app.services.prompts import SCENARIO_ROUTE, detect_scenario
from app.services.store import store


logger = logging.getLogger(__name__)

# Dify 检索包含向量召回与 Rerank 模型调用，单次实测在 0.4–2.6 s 之间波动，
# 是首音频链路上最不可控的一段。景区知识库在会话期间是静态的，同一问题
# 重复出现时直接复用检索结果；知识库变更时由后台接口显式失效缓存。
_cache: "OrderedDict[str, tuple[float, list[Citation], str]]" = OrderedDict()


def _cache_key(query: str) -> str:
    """归一化查询文本，作为缓存键。"""
    return " ".join(query.split()).strip().lower()


def invalidate_cache() -> None:
    """知识库发生变化时清空检索缓存。"""
    if _cache:
        logger.info("retrieval cache invalidated (%d entries)", len(_cache))
    _cache.clear()


def cache_stats() -> dict[str, int]:
    """返回缓存条目数，便于排查与演示说明。"""
    return {"entries": len(_cache)}


def _cache_get(key: str) -> tuple[list[Citation], str] | None:
    """命中且未过期时返回缓存结果。"""
    entry = _cache.get(key)
    if entry is None:
        return None
    created_at, citations, source = entry
    if time.monotonic() - created_at > settings.retrieval_cache_ttl:
        _cache.pop(key, None)
        return None
    _cache.move_to_end(key)
    return list(citations), source


def _cache_put(key: str, citations: list[Citation], source: str) -> None:
    """写入缓存并按容量淘汰最久未用的条目。"""
    _cache[key] = (time.monotonic(), list(citations), source)
    _cache.move_to_end(key)
    limit = max(1, settings.retrieval_cache_size)
    while len(_cache) > limit:
        _cache.popitem(last=False)


# 路径规划场景补充的检索词：让召回能命中含"路线规划"的资料块。
_ROUTE_QUERY_HINTS = ("路线规划", "个性化游览路线", "游览路线")


def _expand_query(query: str) -> str:
    """路径规划场景扩展检索词，其他场景原样透传。"""
    if detect_scenario(query) == SCENARIO_ROUTE:
        return f"{query} {' '.join(_ROUTE_QUERY_HINTS)}"
    return query


def _boost_route_citations(citations: list[Citation]) -> list[Citation]:
    """把含路线条目的引用排到前面，避免路线原文被别的片段挤掉。"""

    def rank(item: Citation) -> int:
        text = item.content or ""
        hits = 0
        if "路线规划" in text:
            hits += 2
        if "个性化游览路线" in text or "游览路线" in text:
            hits += 1
        return -hits

    return sorted(citations, key=rank)


async def retrieve(
    query: str,
    top_k: int | None = None,
) -> tuple[list[Citation], str]:
    """检索景区知识并返回引用列表与实际来源。

    返回值中的 source 取值为 dify、local 或 none。调用方必须保留该字段，
    避免把本地回退结果误报成 Dify 检索结果。

    top_k 缺省取 settings.retrieval_top_k（默认 12 条），便于按需调宽或调窄。
    """
    key = _cache_key(query)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    limit = settings.retrieval_top_k if top_k is None else top_k
    expanded = _expand_query(query)
    try:
        # 首选 Dify 的混合检索和 Rerank，能处理同义表达和跨段落语义召回。
        citations = await dify.retrieve(expanded, top_k=limit)
        if citations:
            citations = _boost_route_citations(citations)
            _cache_put(key, citations, "dify")
            return citations, "dify"
    except Exception as exc:
        logger.warning("Dify retrieval failed, falling back to local index: %s", exc)

    # Dify 不可用或返回空结果时，使用本地分块与 FAQ 关键词检索兜底。
    # 本地兜底不写入缓存，避免 Dify 短暂故障被缓存放大成持续降级。
    local_items = store.search_knowledge(expanded, top_k=max(limit, 6))
    citations = [
        Citation(
            content=item["content"],
            score=item["score"],
            source=item["source"],
        )
        for item in local_items
    ]
    return _boost_route_citations(citations), "local" if citations else "none"
