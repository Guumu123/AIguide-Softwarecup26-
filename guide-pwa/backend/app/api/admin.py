from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.config import settings
from app.models.admin import AvatarUpdate, FaqUpsert, RetrieveRequest
from app.services.dify import DifyNotConfigured, dify
from app.services.retrieval import retrieve
from app.services.store import store


router = APIRouter(prefix="/admin", tags=["admin"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _source(*, persisted: bool, dify_used: bool = False) -> str:
    parts: list[str] = []
    if dify_used:
        parts.append("dify")
    if persisted:
        parts.append("local-db")
    return "+".join(parts) if parts else "sample"


def _provider_document_id(payload: dict) -> str | None:
    document = payload.get("document")
    if isinstance(document, dict):
        return document.get("id")
    data = payload.get("data")
    if isinstance(data, dict):
        return data.get("id") or data.get("document_id")
    return payload.get("document_id") or payload.get("id")


KPIS = [
    {"key": "service_count", "label": "今日服务人次", "value": 286, "unit": "人次", "delta": 12.4},
    {"key": "turn_count", "label": "问答轮次", "value": 1208, "unit": "轮", "delta": 8.7},
    {"key": "satisfaction", "label": "满意度估算", "value": 4.3, "unit": "/5", "delta": 0.2},
    {"key": "first_audio_ms", "label": "首音频延迟", "value": 2180, "unit": "ms", "delta": -6.1},
]

TREND = [
    {"date": "11-12", "service_count": 176, "turn_count": 760, "satisfaction": 4.1},
    {"date": "11-13", "service_count": 201, "turn_count": 846, "satisfaction": 4.2},
    {"date": "11-14", "service_count": 228, "turn_count": 932, "satisfaction": 4.2},
    {"date": "11-15", "service_count": 249, "turn_count": 1010, "satisfaction": 4.3},
    {"date": "11-16", "service_count": 267, "turn_count": 1104, "satisfaction": 4.3},
    {"date": "11-17", "service_count": 274, "turn_count": 1162, "satisfaction": 4.3},
    {"date": "11-18", "service_count": 286, "turn_count": 1208, "satisfaction": 4.3},
]

HOT_QUESTIONS = [
    {"question": "灵山大佛有多高？", "count": 96},
    {"question": "九龙灌浴几点表演？", "count": 81},
    {"question": "梵宫值得看什么？", "count": 64},
    {"question": "带老人怎么安排路线？", "count": 58},
    {"question": "景区门票和开放时间？", "count": 51},
]

DOCUMENTS = [
    {
        "id": "doc-001",
        "filename": "灵山胜境景点事实表.xlsx",
        "doc_type": "景点资料",
        "status": "processed",
        "chunk_count": 126,
        "updated_at": "2026-11-18T08:30:00+08:00",
    },
    {
        "id": "doc-002",
        "filename": "灵山历史文化讲解词.docx",
        "doc_type": "讲解词",
        "status": "processed",
        "chunk_count": 88,
        "updated_at": "2026-11-17T16:20:00+08:00",
    },
    {
        "id": "doc-003",
        "filename": "游客常见问题与标准答案.csv",
        "doc_type": "FAQ",
        "status": "processed",
        "chunk_count": 53,
        "updated_at": "2026-11-16T11:05:00+08:00",
    },
    {
        "id": "doc-004",
        "filename": "2026年冬季表演时间.pdf",
        "doc_type": "运营信息",
        "status": "embedded",
        "chunk_count": 12,
        "updated_at": "2026-11-18T09:40:00+08:00",
    },
]

FAQS = [
    {"id": "faq-001", "question": "灵山大佛通高多少米？", "category": "景点事实", "hits": 96},
    {"id": "faq-002", "question": "九龙灌浴每天有哪些场次？", "category": "表演信息", "hits": 81},
    {"id": "faq-003", "question": "游览灵山胜境需要多长时间？", "category": "路线建议", "hits": 58},
]

CONVERSATIONS = [
    {
        "time": "10:42:18",
        "session_id": "s-demo-018",
        "question": "带父母来灵山，半天怎么走比较轻松？",
        "answer": "建议从灵山大佛开始，乘电梯减少步行，再依次游览九龙灌浴和梵宫。",
        "mode": "voice",
        "emotion": "positive",
        "first_audio_ms": 1940,
        "interrupted": False,
    },
    {
        "time": "10:38:05",
        "session_id": "s-demo-017",
        "question": "九龙灌浴下午还有场次吗？",
        "answer": "请以当日公告为准。当前资料列出的下午场次为 13:00、14:45 和 16:40。",
        "mode": "text",
        "emotion": "neutral",
        "first_audio_ms": None,
        "interrupted": False,
    },
    {
        "time": "10:31:47",
        "session_id": "s-demo-016",
        "question": "我想看佛教艺术，应该重点去哪里？",
        "answer": "重点推荐梵宫和五印坛城，前者看建筑与艺术，后者了解藏传佛教文化。",
        "mode": "voice",
        "emotion": "positive",
        "first_audio_ms": 2360,
        "interrupted": True,
    },
]

SENTIMENT_TREND = [
    {"date": "11-12", "positive": 0.68, "neutral": 0.24, "negative": 0.08},
    {"date": "11-13", "positive": 0.69, "neutral": 0.23, "negative": 0.08},
    {"date": "11-14", "positive": 0.71, "neutral": 0.21, "negative": 0.08},
    {"date": "11-15", "positive": 0.73, "neutral": 0.20, "negative": 0.07},
    {"date": "11-16", "positive": 0.72, "neutral": 0.21, "negative": 0.07},
    {"date": "11-17", "positive": 0.74, "neutral": 0.19, "negative": 0.07},
    {"date": "11-18", "positive": 0.75, "neutral": 0.19, "negative": 0.06},
]

SENTIMENT_TOPICS = [
    {"topic": "表演场次与时间", "count": 168, "sentiment": "neutral"},
    {"topic": "路线与体力安排", "count": 142, "sentiment": "positive"},
    {"topic": "历史文化讲解", "count": 119, "sentiment": "positive"},
    {"topic": "票价与开放时间", "count": 94, "sentiment": "neutral"},
    {"topic": "餐饮与休息点", "count": 61, "sentiment": "negative"},
]

SERVICE_SUGGESTIONS = [
    "补充分时段表演公告，并在回答中明确信息更新时间。",
    "为老人、儿童和半日游游客提供更明确的体力与厕所休息点说明。",
    "对餐饮价格和排队情况的负向反馈，增加现场服务引导和替代方案。",
]

@router.get("/avatar/public")
async def public_avatar() -> dict:
    return store.get_avatar()


@router.get("/overview")
async def overview() -> dict:
    real = store.kpis()
    persisted = real["turn_count"] > 0
    if persisted:
        kpis = [
            {
                "key": "service_count",
                "label": "今日服务人次",
                "value": real["service_count"],
                "unit": "人次",
                "delta": 0,
                "delta_label": "今日实时累计",
            },
            {
                "key": "turn_count",
                "label": "问答轮次",
                "value": real["turn_count"],
                "unit": "轮",
                "delta": 0,
                "delta_label": "今日实时累计",
            },
            {
                "key": "satisfaction",
                "label": "满意度估算",
                "value": real["satisfaction"],
                "unit": "/5",
                "delta": 0,
                "delta_label": "情感估算",
            },
            {
                "key": "first_audio_ms",
                "label": "首音频延迟",
                "value": real["first_audio_ms"],
                "unit": "ms",
                "delta": 0,
                "delta_label": "语音样本均值",
            },
        ]
        conversations = store.recent_turns(limit=8)
        return {
            "source": _source(persisted=True),
            "generated_at": _now(),
            "kpis": kpis,
            "trend": store.daily_trend(),
            "hot_questions": store.hot_questions(),
            "recent_conversations": conversations,
        }
    return {
        "source": _source(persisted=False),
        "generated_at": _now(),
        "kpis": KPIS,
        "trend": TREND,
        "hot_questions": HOT_QUESTIONS,
        "recent_conversations": CONVERSATIONS,
    }


@router.get("/knowledge")
async def knowledge() -> dict:
    local_documents = store.list_documents()
    documents = local_documents
    faqs = store.list_faqs()
    warnings: list[str] = []
    remote_loaded = False
    if settings.dify_configured:
        try:
            remote_documents = await dify.list_documents()
            remote_loaded = True
            known = {
                item.get("provider_doc_id") or item["id"] for item in local_documents
            }
            documents = local_documents + [
                item for item in remote_documents if item["id"] not in known
            ]
        except httpx.HTTPError as exc:
            warnings.append(f"Dify 文档列表读取失败，已显示本地索引：{exc}")
    if not documents:
        documents = DOCUMENTS
        warnings.append("尚未上传本地文档，当前显示样例文档。")
    if not faqs:
        faqs = FAQS
        warnings.append("尚无本地 FAQ，当前显示样例问题。")
    persisted = bool(local_documents or store.list_faqs())

    return {
        "source": _source(persisted=persisted, dify_used=remote_loaded),
        "generated_at": _now(),
        "warning": " ".join(warnings) or None,
        "scenic_area": "灵山胜境",
        "binding": {
            "provider": "Dify",
            "dataset_id": settings.dify_dataset_id or "demo-dataset",
            "dataset_name": "灵山胜境知识库",
            "configured": settings.dify_configured,
            "local_documents": len(local_documents),
            "local_mode": not settings.dify_configured,
        },
        "documents": documents,
        "faqs": faqs,
    }


@router.post("/knowledge/retrieve")
async def knowledge_retrieve(request: RetrieveRequest) -> dict:
    citations, source = await retrieve(request.query, top_k=request.top_k)
    if citations:
        return {
            "source": source,
            "query": request.query,
            "items": [item.model_dump() for item in citations],
        }

    demo_items = [
        {
            "content": "灵山大佛通高88米，其中佛体79米、莲花瓣9米。",
            "score": 0.96,
            "source": "灵山胜境景点事实表.xlsx",
        },
        {
            "content": "灵山大佛位于灵山胜境文化园区，是景区的标志性景点。",
            "score": 0.83,
            "source": "灵山历史文化讲解词.docx",
        },
    ]
    return {
        "source": "sample",
        "query": request.query,
        "items": demo_items,
    }


@router.post("/knowledge/upload")
async def knowledge_upload(
    file: UploadFile = File(...),
    doc_type: str = Form(default="景区资料"),
) -> dict:
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文档超过 20 MiB 限制")

    document = store.add_document(
        filename=file.filename or "document",
        doc_type=doc_type,
        mime_type=file.content_type or "application/octet-stream",
        content=content,
    )
    warning = None
    provider_doc_id = None
    result: dict | None = None
    try:
        result = await dify.upload_document(
            filename=file.filename or "document",
            content=content,
            mime_type=file.content_type or "application/octet-stream",
        )
        provider_doc_id = _provider_document_id(result)
        if provider_doc_id:
            document = store.mark_document_provider(
                document["id"],
                provider_doc_id,
            ) or document
    except DifyNotConfigured:
        warning = "文档已保存到本地索引；未配置 Dify，当前使用关键词检索。"
    except httpx.HTTPError as exc:
        store.mark_document_error(document["id"], str(exc))
        document = store.get_document(document["id"]) or document
        warning = f"文档已保存到本地索引，但提交 Dify 失败：{exc}"
    return {
        "source": _source(persisted=True, dify_used=bool(provider_doc_id)),
        "doc_type": doc_type,
        "result": result,
        "provider_doc_id": provider_doc_id,
        "document": document,
        "warning": warning,
        "message": (
            "文档已提交 Dify 解析与索引。"
            if provider_doc_id
            else "文档已保存到本地知识索引。"
        ),
    }


@router.delete("/knowledge/documents/{document_id}")
async def knowledge_delete(document_id: str) -> dict:
    local = store.get_document(document_id)
    provider_doc_id = (local or {}).get("provider_doc_id") or (
        document_id if not local else None
    )
    if not local and not settings.dify_configured:
        raise HTTPException(status_code=404, detail="文档不存在，样例文档不可删除")
    try:
        if provider_doc_id and settings.dify_configured:
            await dify.delete_document(provider_doc_id)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    deleted = store.delete_document(document_id)
    if not deleted and not provider_doc_id:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {
        "source": _source(persisted=bool(store.list_documents())),
        "deleted": document_id,
        "provider_doc_id": provider_doc_id,
    }


@router.post("/knowledge/faqs")
async def knowledge_faq_create(request: FaqUpsert) -> dict:
    faq = store.save_faq(
        faq_id=None,
        scenic_area="灵山胜境",
        **request.model_dump(),
    )
    return {"source": "local-db", "faq": faq}


@router.put("/knowledge/faqs/{faq_id}")
async def knowledge_faq_update(faq_id: str, request: FaqUpsert) -> dict:
    faq = store.save_faq(
        faq_id=faq_id,
        scenic_area="灵山胜境",
        **request.model_dump(),
    )
    if not faq:
        raise HTTPException(status_code=404, detail="FAQ 不存在")
    return {"source": "local-db", "faq": faq}


@router.delete("/knowledge/faqs/{faq_id}")
async def knowledge_faq_delete(faq_id: str) -> dict:
    if not store.delete_faq(faq_id):
        raise HTTPException(status_code=404, detail="FAQ 不存在")
    return {"source": "local-db", "deleted": faq_id}


@router.get("/avatar")
async def avatar() -> dict:
    return {
        "source": "local-db",
        "generated_at": _now(),
        "profile": store.get_avatar(),
    }


@router.put("/avatar")
async def update_avatar(update: AvatarUpdate) -> dict:
    profile = store.save_avatar(update.model_dump())
    return {
        "source": "local-db",
        "message": "形象配置已持久化；游客端将读取已发布配置。",
        "profile": profile,
    }


@router.get("/sentiment")
async def sentiment() -> dict:
    real = store.sentiment()
    if real.get("sample_size", 0) > 0:
        start = datetime.now(timezone.utc).astimezone().date() - timedelta(days=6)
        return {
            "source": _source(persisted=True),
            "generated_at": _now(),
            "period": f"{start.isoformat()} 至 {_now()[:10]}",
            "sample_size": real["sample_size"],
            "estimated": True,
            "summary": real["summary"],
            "trend": real["trend"],
            "topics": real["topics"],
            "suggestions": real["suggestions"],
            "representative_quotes": real["representative_quotes"],
        }
    return {
        "source": _source(persisted=False),
        "generated_at": _now(),
        "period": "2026-11-12 至 2026-11-18",
        "sample_size": 1208,
        "estimated": True,
        "summary": {
            "positive": 0.75,
            "neutral": 0.19,
            "negative": 0.06,
            "satisfaction": 4.3,
        },
        "trend": SENTIMENT_TREND,
        "topics": SENTIMENT_TOPICS,
        "suggestions": SERVICE_SUGGESTIONS,
        "representative_quotes": [
            {"sentiment": "positive", "text": "讲解会把历史故事和眼前景点对应起来，很好理解。"},
            {"sentiment": "neutral", "text": "想知道下午的表演时间，但担心信息不是当天最新。"},
            {"sentiment": "negative", "text": "带老人走了很久，希望路线里能标出休息点。"},
        ],
    }


@router.get("/dashboard")
async def dashboard() -> dict:
    real = store.kpis()
    if real["turn_count"] > 0:
        health = store.dashboard_health()
        return {
            "source": _source(persisted=True),
            "generated_at": _now(),
            "kpis": [
                {
                    "key": "service_count",
                    "label": "今日服务人次",
                    "value": real["service_count"],
                    "unit": "人次",
                    "delta": 0,
                    "delta_label": "今日实时累计",
                },
                {
                    "key": "turn_count",
                    "label": "问答轮次",
                    "value": real["turn_count"],
                    "unit": "轮",
                    "delta": 0,
                    "delta_label": "今日实时累计",
                },
                {
                    "key": "satisfaction",
                    "label": "满意度估算",
                    "value": real["satisfaction"],
                    "unit": "/5",
                    "delta": 0,
                    "delta_label": "情感估算",
                },
                {
                    "key": "first_audio_ms",
                    "label": "首音频延迟",
                    "value": real["first_audio_ms"],
                    "unit": "ms",
                    "delta": 0,
                    "delta_label": "语音样本均值",
                },
            ],
            "hourly": store.hourly(),
            "hot_questions": store.hot_questions(),
            "recent_conversations": store.recent_turns(limit=3),
            "health": {
                "omni_configured": settings.omni_configured,
                "dify_configured": settings.dify_configured,
                "storage": "sqlite",
                "local_documents": len(store.list_documents()),
                "interrupt_rate": health["interrupt_rate"],
                "kb_hit_rate": health["kb_hit_rate"],
            },
        }
    hourly = [
        {"hour": "08:00", "service_count": 12, "turn_count": 31},
        {"hour": "09:00", "service_count": 34, "turn_count": 92},
        {"hour": "10:00", "service_count": 58, "turn_count": 176},
        {"hour": "11:00", "service_count": 71, "turn_count": 214},
        {"hour": "12:00", "service_count": 39, "turn_count": 108},
        {"hour": "13:00", "service_count": 46, "turn_count": 137},
        {"hour": "14:00", "service_count": 52, "turn_count": 162},
        {"hour": "15:00", "service_count": 48, "turn_count": 149},
    ]
    return {
        "source": _source(persisted=False),
        "generated_at": _now(),
        "kpis": KPIS,
        "hourly": hourly,
        "hot_questions": HOT_QUESTIONS[:5],
        "recent_conversations": CONVERSATIONS,
        "health": {
            "omni_configured": settings.omni_configured,
            "dify_configured": settings.dify_configured,
            "storage": "sqlite",
            "local_documents": len(store.list_documents()),
            "interrupt_rate": 0.083,
            "kb_hit_rate": 0.87,
        },
    }


@router.get("/conversations")
async def conversations() -> dict:
    items = store.recent_turns(limit=100)
    if items:
        return {
            "source": _source(persisted=True),
            "generated_at": _now(),
            "total": len(items),
            "items": items,
        }
    return {
        "source": _source(persisted=False),
        "generated_at": _now(),
        "total": len(CONVERSATIONS),
        "items": CONVERSATIONS,
    }


@router.get("/routes/analytics")
async def route_analytics() -> dict:
    real = store.route_analytics()
    if real.get("generated", 0) > 0:
        return {
            "source": _source(persisted=True),
            "generated_at": _now(),
            "summary": {
                "generated": real["generated"],
                "adopted": real["adopted"],
                "completed": real["completed"],
                "average_rating": real["average_rating"],
            },
            "interests": real["interests"],
        }
    return {
        "source": _source(persisted=False),
        "generated_at": _now(),
        "summary": {
            "generated": 386,
            "adopted": 248,
            "completed": 173,
            "average_rating": 4.4,
        },
        "interests": [
            {"name": "历史文化", "share": 0.38},
            {"name": "自然风光", "share": 0.27},
            {"name": "亲子游览", "share": 0.19},
            {"name": "建筑艺术", "share": 0.16},
        ],
    }
