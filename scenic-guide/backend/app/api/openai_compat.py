"""面向 Open-LLM-VTuber 的 OpenAI 兼容聊天接口。

数字人只认识 /v1/chat/completions 协议，因此本模块把景区检索、Omni 生成、
本地回退和对话落库封装成一个标准 Chat Completions 响应，避免修改上游底座。
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.services.omni import omni
from app.services.prompts import (
    SCENARIO_ROUTE,
    detect_scenario,
    route_fallback_answer,
)
from app.services.retrieval import retrieve
from app.services.store import store


logger = logging.getLogger(__name__)
router = APIRouter()
# 对外暴露的固定模型名，实际模型由网关内部路由决定。
MODEL_NAME = "scenic-guide"


def _last_user_text(messages: list[dict]) -> str:
    """从 OpenAI 消息列表中提取最后一条用户文本。"""
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = [
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") in {"text", "input_text"}
            ]
            return "\n".join(part for part in parts if part).strip()
    return ""


def _clean_chunk(text: str, limit: int = 220) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip("，。；;,. ") + "…"


def _query_bigrams(question: str) -> set[str]:
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", question))
    for word in (
        "请问",
        "一下",
        "多少",
        "什么",
        "怎么",
        "是否",
        "可以",
        "这个",
        "那个",
        "景区",
        "灵山",
    ):
        chinese = chinese.replace(word, "")
    return {chinese[index : index + 2] for index in range(len(chinese) - 1)}


def _best_sentence(question: str, citations: list) -> str:
    """在引用片段中挑选与问题最相关的一句证据。

    这里使用中文二元组和问题类型加权，重点保证高度、票价、时间等数字事实
    不会被无关的长段落覆盖。
    """
    bigrams = _query_bigrams(question)
    wants_number = bool(re.search(r"多少|几|高|长|宽|远|时间|票价|米|公里", question))
    wants_height = bool(re.search(r"多高|高度|通高|身高|总高", question))
    wants_subject_height = wants_height and not re.search(
        r"佛手|手掌|佛脚|梵宫|塔|门|桥", question
    )
    wants_price = bool(re.search(r"票价|门票|价格|多少钱|费用", question))
    wants_time = bool(re.search(r"几点|场次|演出|开放时间|营业时间", question))
    candidates: list[tuple[float, str]] = []
    for citation in citations:
        for sentence in re.split(r"(?<=[。！？!?])|\n+", citation.content):
            sentence = _clean_chunk(sentence, limit=160)
            if len(sentence) < 8:
                continue
            score = sum(3 for bigram in bigrams if bigram in sentence)
            if wants_number and re.search(r"\d", sentence):
                score += 5
            if wants_height and re.search(
                r"(?:通高|总高|身高|高|米).{0,12}\d+(?:\.\d+)?\s*(?:米|m)",
                sentence,
                re.IGNORECASE,
            ):
                score += 7
            if wants_subject_height and re.search(
                r"(?:通高|总高|身高|佛体)\D{0,10}\d+(?:\.\d+)?\s*米",
                sentence,
            ):
                score += 9
            if wants_price and re.search(r"\d+(?:\.\d+)?\s*元", sentence):
                score += 7
            if wants_time and re.search(r"\d{1,2}[:：]\d{2}|\d{1,2}\s*点", sentence):
                score += 5
            candidates.append((score, sentence))
    if not candidates:
        return ""
    return max(candidates, key=lambda item: item[0])[1]


def _fallback_answer(question: str, citations: list) -> str:
    """模型不可用或未配置 Key 时，用检索证据生成可演示的模板化回答。"""
    if detect_scenario(question) == SCENARIO_ROUTE:
        # 路径规划问题优先按"第几站"的顺序回退，避免把箭头长串直接念出来。
        context_text = "\n\n".join(citation.content for citation in citations)
        route_answer = route_fallback_answer(context_text, question)
        if route_answer:
            return route_answer
    if not citations:
        return (
            "这个问题我在当前景区资料里没有找到可靠依据。"
            "你可以换一种问法，或到游客服务中心确认。"
        )
    evidence = _best_sentence(question, citations) or _clean_chunk(
        citations[0].content, limit=160
    )
    evidence = evidence.rstrip("。！？!?；;，, ")
    return f"我从景区资料中查到：{evidence}。更精确的信息建议以现场公告为准。"


async def _answer_text(question: str, context: list[str]) -> AsyncIterator[str]:
    """优先流式调用 Omni；未配置 Key 时不产生内容，由调用方走本地回退。"""
    if omni.api_key:
        async for chunk in omni.stream_text(question, context):
            if chunk:
                yield chunk


def _chunk_payload(
    response_id: str,
    created: int,
    *,
    content: str | None = None,
    role: str | None = None,
    finish_reason: str | None = None,
) -> dict:
    delta: dict[str, str] = {}
    if role:
        delta["role"] = role
    if content is not None:
        delta["content"] = content
    return {
        "id": response_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": MODEL_NAME,
        "choices": [
            {
                "index": 0,
                "delta": delta,
                "finish_reason": finish_reason,
            }
        ],
    }


def _sse(payload: dict | str) -> str:
    if isinstance(payload, str):
        return f"data: {payload}\n\n"
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/chat/completions")
async def chat_completions(request: Request):
    """OpenAI 兼容入口：检索知识、生成回答并记录本轮对话。

    stream=true 时按 Chat Completions chunk 协议返回 SSE；stream=false 时返回
    一个完整的 chat.completion 对象。两条路径共享同一套检索和落库逻辑。
    """
    body = await request.json()
    messages = body.get("messages") or []
    question = _last_user_text(messages)
    stream = bool(body.get("stream"))
    response_id = f"chatcmpl-{uuid.uuid4().hex}"
    created = int(time.time())
    session_id = request.headers.get("x-session-id", "open-llm-vtuber")
    turn_id = uuid.uuid4().hex

    # 先检索景区资料，再把引用文本作为 Omni 的上下文。
    citations, retrieval_source = await retrieve(question) if question else ([], "none")
    context = [item.content for item in citations]
    started = time.perf_counter()

    if not stream:
        # 非流式路径：收集完整回答；Omni 异常时立即降级为本地证据句。
        parts: list[str] = []
        try:
            async for chunk in _answer_text(question, context):
                parts.append(chunk)
        except Exception as exc:
            logger.warning("Omni text generation failed, using local fallback: %s", exc)
            parts = [_fallback_answer(question, citations)]
        if not parts:
            parts = [_fallback_answer(question, citations)]
        answer = "".join(parts)
        # 无论模型还是回退路径，都把本轮结果写入 SQLite 供后台统计。
        store.record_turn(
            session_id=session_id,
            turn_id=turn_id,
            input_mode="text",
            question=question or None,
            answer=answer,
            citations=[item.model_dump() for item in citations],
            retrieval_source=retrieval_source,
            model=omni.model if omni.api_key else "local-knowledge",
            total_ms=round((time.perf_counter() - started) * 1000),
        )
        return JSONResponse(
            {
                "id": response_id,
                "object": "chat.completion",
                "created": created,
                "model": MODEL_NAME,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": answer},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                },
            }
        )

    async def event_stream() -> AsyncIterator[str]:
        """按 OpenAI SSE chunk 格式输出首角色帧、文本增量和结束帧。"""
        answer_parts: list[str] = []
        yield _sse(
            _chunk_payload(
                response_id,
                created,
                role="assistant",
            )
        )
        try:
            if not question:
                raise ValueError("empty user message")
            async for chunk in _answer_text(question, context):
                answer_parts.append(chunk)
                yield _sse(_chunk_payload(response_id, created, content=chunk))
            if not answer_parts:
                raise ValueError("empty model response")
        except Exception as exc:
            logger.warning("Streaming answer failed, using local fallback: %s", exc)
            fallback = _fallback_answer(question, citations)
            if not answer_parts:
                answer_parts.append(fallback)
                yield _sse(_chunk_payload(response_id, created, content=fallback))

        answer = "".join(answer_parts)
        store.record_turn(
            session_id=session_id,
            turn_id=turn_id,
            input_mode="text",
            question=question or None,
            answer=answer,
            citations=[item.model_dump() for item in citations],
            retrieval_source=retrieval_source,
            model=omni.model if omni.api_key else "local-knowledge",
            total_ms=round((time.perf_counter() - started) * 1000),
        )
        yield _sse(
            _chunk_payload(
                response_id,
                created,
                finish_reason="stop",
            )
        )
        yield _sse("[DONE]")

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
