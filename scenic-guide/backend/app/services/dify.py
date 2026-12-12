"""Dify Dataset API 适配器。

网关只调用 Dify 的文档与检索接口，不直接访问 Dify 内部数据库。
该层负责把 Dify 返回结构转换成项目内部统一的 Citation 模型。
"""

from __future__ import annotations

import json

import httpx

from app.config import settings
from app.models.schemas import Citation
from app.services.http_client import shared_client


class DifyNotConfigured(RuntimeError):
    pass


def _raise_for_status(response: httpx.Response) -> None:
    if response.is_error:
        detail = response.text.strip() or response.reason_phrase
        raise httpx.HTTPStatusError(
            f"Dify API {response.status_code}: {detail[:1000]}",
            request=response.request,
            response=response,
        )


class DifyAdapter:
    """封装景区 Dataset 的检索、上传、删除和列表查询。"""

    def __init__(self) -> None:
        self.base_url = settings.dify_base_url
        self.api_key = settings.dify_api_key
        self.dataset_id = settings.dify_dataset_id

    async def warmup(self) -> bool:
        """预热检索分支：打通 Dify 连接与向量库/模型路由。"""
        if not settings.dify_configured:
            return False
        try:
            await self.retrieve("灵山大佛", top_k=1)
        except Exception:  # noqa: BLE001
            return False
        return True

    async def retrieve(self, query: str, top_k: int = 4) -> list[Citation]:
        """使用混合检索和显式 Rerank 模型召回景区资料。"""
        if not settings.dify_configured:
            return []

        retrieval_model: dict = {
            "search_method": "hybrid_search",
            "reranking_enable": settings.dify_rerank_configured,
            "top_k": top_k,
            "score_threshold_enabled": False,
        }
        if settings.dify_rerank_configured:
            retrieval_model.update(
                {
                    "reranking_mode": "reranking_model",
                    "reranking_model": {
                        "reranking_provider_name": settings.dify_rerank_provider,
                        "reranking_model_name": settings.dify_rerank_model,
                    },
                }
            )
        payload = {
            "query": query,
            "retrieval_model": retrieval_model,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.base_url}/datasets/{self.dataset_id}/retrieve"
        # 复用长连接，避免每轮检索都重新握手；共享客户端由应用退出时统一关闭。
        client = shared_client("dify", httpx.Timeout(20.0, connect=10.0))
        response = await client.post(url, headers=headers, json=payload)
        _raise_for_status(response)
        body = response.json()

        citations: list[Citation] = []
        for record in body.get("records", []):
            segment = record.get("segment") or {}
            document = segment.get("document") or {}
            citations.append(
                Citation(
                    content=segment.get("content", ""),
                    score=record.get("score"),
                    source=document.get("name"),
                )
            )
        return citations

    async def upload_document(
        self,
        filename: str,
        content: bytes,
        mime_type: str,
    ) -> dict:
        """把管理后台上传的文档提交给 Dify 解析和向量化。"""
        if not settings.dify_configured:
            raise DifyNotConfigured("Dify dataset is not configured")

        headers = {"Authorization": f"Bearer {self.api_key}"}
        data = {
            "data": json.dumps(
                {
                    "indexing_technique": "high_quality",
                    "process_rule": {"mode": "automatic"},
                    "doc_language": "Chinese",
                },
                ensure_ascii=False,
            )
        }
        files = {"file": (filename, content, mime_type)}
        url = f"{self.base_url}/datasets/{self.dataset_id}/document/create-by-file"
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                url,
                headers=headers,
                data=data,
                files=files,
            )
            _raise_for_status(response)
            return response.json()

    async def delete_document(self, document_id: str) -> None:
        """同时删除 Dify 中的文档及其向量片段。"""
        if not settings.dify_configured:
            raise DifyNotConfigured("Dify dataset is not configured")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        url = (
            f"{self.base_url}/datasets/{self.dataset_id}/documents/{document_id}"
        )
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.delete(url, headers=headers)
            _raise_for_status(response)

    async def list_documents(self, limit: int = 100) -> list[dict]:
        """读取 Dify 文档列表，供管理后台合并展示。"""
        if not settings.dify_configured:
            raise DifyNotConfigured("Dify dataset is not configured")
        headers = {"Authorization": f"Bearer {self.api_key}"}
        url = f"{self.base_url}/datasets/{self.dataset_id}/documents"
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(
                url,
                headers=headers,
                params={"page": 1, "limit": limit},
            )
            _raise_for_status(response)
            body = response.json()

        documents: list[dict] = []
        for item in body.get("data", []):
            documents.append(
                {
                    "id": item.get("id", ""),
                    "filename": item.get("name", "未命名文档"),
                    "doc_type": item.get("doc_form", "text_model"),
                    "status": item.get("indexing_status", "unknown"),
                    "chunk_count": item.get("segment_count", 0),
                    "updated_at": item.get("updated_at")
                    or item.get("created_at"),
                }
            )
        return documents


dify = DifyAdapter()
