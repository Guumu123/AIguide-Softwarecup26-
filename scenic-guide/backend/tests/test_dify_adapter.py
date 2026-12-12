from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from app.services import dify as dify_module
from app.services.dify import DifyAdapter


class FakeResponse:
    is_error = False
    status_code = 200
    reason_phrase = "OK"
    text = ""

    def __init__(self, body: dict) -> None:
        self._body = body

    def json(self) -> dict:
        return self._body


class FakeAsyncClient:
    calls: list[dict] = []

    def __init__(self, *, timeout: float = 0.0, limits=None) -> None:
        self.timeout = timeout
        self.limits = limits

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None

    async def post(self, url: str, **kwargs) -> FakeResponse:
        self.calls.append({"method": "POST", "url": url, **kwargs})
        if url.endswith("/retrieve"):
            return FakeResponse(
                {
                    "records": [
                        {
                            "score": 0.93,
                            "segment": {
                                "content": "灵山大佛通高88米。",
                                "document": {"name": "运营信息.md"},
                            },
                        }
                    ]
                }
            )
        return FakeResponse({"document": {"id": "doc-1"}, "batch": "batch-1"})


def _fake_settings() -> SimpleNamespace:
    return SimpleNamespace(
        dify_base_url="http://dify.test/v1",
        dify_api_key="test-key",
        dify_dataset_id="dataset-1",
        dify_configured=True,
        dify_rerank_configured=True,
        dify_rerank_provider="langgenius/tongyi/tongyi",
        dify_rerank_model="gte-rerank-v2",
    )


def test_retrieve_uses_hybrid_search_with_explicit_reranker(monkeypatch) -> None:
    FakeAsyncClient.calls = []
    monkeypatch.setattr(dify_module, "settings", _fake_settings())
    # 检索走复用长连接，这里替换连接工厂而不是全局 httpx.AsyncClient。
    monkeypatch.setattr(
        dify_module,
        "shared_client",
        lambda name, timeout: FakeAsyncClient(timeout=timeout),
    )

    citations = asyncio.run(DifyAdapter().retrieve("灵山大佛有多高？", top_k=3))

    call = FakeAsyncClient.calls[0]
    assert call["url"] == "http://dify.test/v1/datasets/dataset-1/retrieve"
    assert call["json"]["retrieval_model"] == {
        "search_method": "hybrid_search",
        "reranking_enable": True,
        "top_k": 3,
        "score_threshold_enabled": False,
        "reranking_mode": "reranking_model",
        "reranking_model": {
            "reranking_provider_name": "langgenius/tongyi/tongyi",
            "reranking_model_name": "gte-rerank-v2",
        },
    }
    assert citations[0].content == "灵山大佛通高88米。"
    assert citations[0].source == "运营信息.md"


def test_upload_uses_singular_document_route_and_chinese_language(monkeypatch) -> None:
    FakeAsyncClient.calls = []
    monkeypatch.setattr(dify_module, "settings", _fake_settings())
    monkeypatch.setattr(dify_module.httpx, "AsyncClient", FakeAsyncClient)

    result = asyncio.run(
        DifyAdapter().upload_document(
            filename="灵山资料.md",
            content=b"test",
            mime_type="text/markdown",
        )
    )

    call = FakeAsyncClient.calls[0]
    assert call["url"] == (
        "http://dify.test/v1/datasets/dataset-1/document/create-by-file"
    )
    assert json.loads(call["data"]["data"])["doc_language"] == "Chinese"
    assert result["document"]["id"] == "doc-1"
