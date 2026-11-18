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
    try:
        citations = await dify.retrieve(query, top_k=top_k)
        if citations:
            return citations, "dify"
    except Exception as exc:
        logger.warning("Dify retrieval failed, falling back to local index: %s", exc)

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
