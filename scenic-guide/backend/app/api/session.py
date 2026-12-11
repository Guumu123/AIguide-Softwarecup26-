"""文本对话 WebSocket 接口。

该接口支持会话开始、文本轮次、取消当前轮次和流式文本增量。当前音频仍走
HTTP 上传，不在 WebSocket 中传输，以保持半双工语音链路边界清晰。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.services.omni import OmniNotConfigured, omni
from app.services.retrieval import retrieve
from app.services.store import store


router = APIRouter()


async def _send(ws: WebSocket, event: dict[str, Any]) -> None:
    await ws.send_json(event)


async def _run_text_turn(
    ws: WebSocket,
    session_id: str,
    turn_id: str,
    text: str,
    scenic_area: str = "灵山胜境",
) -> None:
    """执行一轮文本问答，并向 WebSocket 推送开始、增量、取消或完成事件。"""
    started = time.perf_counter()
    citations, retrieval_source = await retrieve(text)
    context = [item.content for item in citations]
    answer_parts: list[str] = []
    await _send(
        ws,
        {
            "type": "turn.started",
            "session_id": session_id,
            "turn_id": turn_id,
            "citations": [item.model_dump() for item in citations],
        },
    )

    seq = 0
    try:
        async for chunk in omni.stream_text(text, context):
            answer_parts.append(chunk)
            seq += 1
            await _send(
                ws,
                {
                    "type": "assistant.text.delta",
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "seq": seq,
                    "text": chunk,
                },
            )
    except OmniNotConfigured:
        store.record_turn(
            session_id=session_id,
            turn_id=turn_id,
            input_mode="text",
            question=text,
            answer=None,
            citations=[item.model_dump() for item in citations],
            retrieval_source=retrieval_source,
            model=omni.model,
            error_code="OMNI_NOT_CONFIGURED",
            scenic_area=scenic_area,
        )
        await _send(
            ws,
            {
                "type": "error",
                "session_id": session_id,
                "turn_id": turn_id,
                "code": "OMNI_NOT_CONFIGURED",
                "message": "Set DASHSCOPE_API_KEY before using the model.",
            },
        )
        return
    except asyncio.CancelledError:
        store.record_turn(
            session_id=session_id,
            turn_id=turn_id,
            input_mode="text",
            question=text,
            answer="".join(answer_parts),
            citations=[item.model_dump() for item in citations],
            retrieval_source=retrieval_source,
            model=omni.model,
            total_ms=round((time.perf_counter() - started) * 1000),
            interrupted=True,
            scenic_area=scenic_area,
        )
        await _send(
            ws,
            {
                "type": "turn.cancelled",
                "session_id": session_id,
                "turn_id": turn_id,
            },
        )
        raise
    except Exception as exc:
        store.record_turn(
            session_id=session_id,
            turn_id=turn_id,
            input_mode="text",
            question=text,
            answer="".join(answer_parts),
            citations=[item.model_dump() for item in citations],
            retrieval_source=retrieval_source,
            model=omni.model,
            total_ms=round((time.perf_counter() - started) * 1000),
            error_code="OMNI_ERROR",
            scenic_area=scenic_area,
        )
        await _send(
            ws,
            {
                "type": "error",
                "session_id": session_id,
                "turn_id": turn_id,
                "code": "OMNI_ERROR",
                "message": str(exc),
            },
        )
        return

    store.record_turn(
        session_id=session_id,
        turn_id=turn_id,
        input_mode="text",
        question=text,
        answer="".join(answer_parts),
        citations=[item.model_dump() for item in citations],
        retrieval_source=retrieval_source,
        model=omni.model,
        total_ms=round((time.perf_counter() - started) * 1000),
        scenic_area=scenic_area,
    )
    await _send(
        ws,
        {
            "type": "turn.done",
            "session_id": session_id,
            "turn_id": turn_id,
        },
    )


@router.websocket("/ws/session")
async def session_socket(ws: WebSocket) -> None:
    """维护单个会话连接，并保证同一时间只有一个活动轮次。"""
    await ws.accept()
    active_turn: asyncio.Task | None = None
    try:
        while True:
            event = await ws.receive_json()
            event_type = event.get("type")

            if event_type == "session.start":
                store.touch_session(
                    event.get("session_id") or "anonymous",
                    event.get("scenic_area") or "灵山胜境",
                )
                await _send(
                    ws,
                    {
                        "type": "session.ready",
                        "session_id": event.get("session_id"),
                    },
                )
                continue

            if event_type == "user.text":
                # 新问题到达时取消旧轮次，避免旧回答继续写入播放队列。
                if active_turn and not active_turn.done():
                    active_turn.cancel()
                active_turn = asyncio.create_task(
                    _run_text_turn(
                        ws,
                        event["session_id"],
                        event["turn_id"],
                        event["text"],
                        event.get("scenic_area") or "灵山胜境",
                    )
                )
                continue

            if event_type == "turn.cancel":
                # 用户手动打断只终止当前生成任务，并记录取消状态。
                if active_turn and not active_turn.done():
                    active_turn.cancel()
                await _send(
                    ws,
                    {
                        "type": "turn.cancelled",
                        "session_id": event.get("session_id"),
                        "turn_id": event.get("turn_id"),
                    },
                )
                continue

            if event_type in {"user.audio.start", "user.audio.chunk"}:
                # 明确拒绝 WebSocket 音频，引导客户端使用 HTTP 音频接口。
                await _send(
                    ws,
                    {
                        "type": "error",
                        "session_id": event.get("session_id"),
                        "turn_id": event.get("turn_id"),
                        "code": "USE_HTTP_AUDIO",
                        "message": "当前请通过 POST /api/chat/audio 提交 WAV 音频。",
                    },
                )
                continue

            await _send(
                ws,
                {
                    "type": "error",
                    "session_id": event.get("session_id"),
                    "code": "UNKNOWN_EVENT",
                },
            )
    except WebSocketDisconnect:
        pass
    finally:
        if active_turn and not active_turn.done():
            active_turn.cancel()
