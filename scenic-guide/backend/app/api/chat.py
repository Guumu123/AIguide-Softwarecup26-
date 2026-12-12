"""文本、语音和流式问答的 HTTP 接口。

这些接口直接服务 Web/PWA 和数字人适配层，负责在 Omni、检索层和 SQLite
之间组织一次完整问答，并通过 SSE 把文本与音频分片尽早推给浏览器。
"""

import base64
import asyncio
import json
import logging
import time

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.config import settings
from app.models.schemas import ChatRequest, ChatResponse, TranscriptionResponse
from app.services.omni import OmniNotConfigured, OmniUpstreamError, omni
from app.services.retrieval import retrieve
from app.services.store import store


logger = logging.getLogger(__name__)


router = APIRouter()


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    """普通文本问答：检索后调用 Omni 文本流并记录本轮结果。"""
    started = time.perf_counter()
    citations, retrieval_source = await retrieve(request.text)
    context = [item.content for item in citations]
    chunks: list[str] = []
    try:
        async for chunk in omni.stream_text(request.text, context):
            chunks.append(chunk)
    except OmniNotConfigured as exc:
        store.record_turn(
            session_id=request.session_id,
            turn_id=request.turn_id,
            input_mode="text",
            question=request.text,
            answer=None,
            citations=[item.model_dump() for item in citations],
            retrieval_source=retrieval_source,
            model=omni.model,
            error_code="OMNI_NOT_CONFIGURED",
            scenic_area=request.scenic_area or "灵山胜境",
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (OmniUpstreamError, ValueError) as exc:
        store.record_turn(
            session_id=request.session_id,
            turn_id=request.turn_id,
            input_mode="text",
            question=request.text,
            answer="".join(chunks),
            citations=[item.model_dump() for item in citations],
            retrieval_source=retrieval_source,
            model=omni.model,
            error_code="UPSTREAM_ERROR",
            scenic_area=request.scenic_area or "灵山胜境",
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    answer = "".join(chunks)
    store.record_turn(
        session_id=request.session_id,
        turn_id=request.turn_id,
        input_mode="text",
        question=request.text,
        answer=answer,
        citations=[item.model_dump() for item in citations],
        retrieval_source=retrieval_source,
        model=omni.model,
        total_ms=round((time.perf_counter() - started) * 1000),
        scenic_area=request.scenic_area or "灵山胜境",
    )
    return ChatResponse(
        answer=answer,
        citations=citations,
        retrieval_source=retrieval_source,
        model=omni.model,
    )


@router.post("/chat/audio", response_model=ChatResponse)
async def chat_audio(
    audio: UploadFile = File(...),
    text: str = Form(default=""),
    session_id: str = Form(default="audio"),
    turn_id: str = Form(default="audio-turn"),
) -> ChatResponse:
    """完整音频问答：转写、检索、生成文本和音频后一次性返回。"""
    started = time.perf_counter()
    wav = await audio.read()
    try:
        question = text.strip() or await omni.transcribe_audio(wav)
        citations, retrieval_source = await retrieve(question)
        context = [item.content for item in citations]
        answer_parts: list[str] = []
        audio_pcm = bytearray()
        first_audio_ms: int | None = None
        async for delta in omni.stream_speech(question, context):
            answer_parts.append(delta.text)
            if delta.audio_pcm:
                if first_audio_ms is None:
                    first_audio_ms = round((time.perf_counter() - started) * 1000)
                audio_pcm.extend(delta.audio_pcm)
    except OmniNotConfigured as exc:
        store.record_turn(
            session_id=session_id,
            turn_id=turn_id,
            input_mode="voice",
            question=text.strip() or None,
            answer=None,
            model=omni.model,
            error_code="OMNI_NOT_CONFIGURED",
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (OmniUpstreamError, ValueError) as exc:
        store.record_turn(
            session_id=session_id,
            turn_id=turn_id,
            input_mode="voice",
            question=text.strip() or None,
            answer=None,
            model=omni.model,
            error_code="UPSTREAM_ERROR",
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    answer = "".join(answer_parts)
    total_ms = round((time.perf_counter() - started) * 1000)
    store.record_turn(
        session_id=session_id,
        turn_id=turn_id,
        input_mode="voice",
        question=question,
        answer=answer,
        citations=[item.model_dump() for item in citations],
        retrieval_source=retrieval_source,
        model=omni.model,
        first_audio_ms=first_audio_ms,
        total_ms=total_ms,
    )
    return ChatResponse(
        question=question,
        answer=answer,
        citations=citations,
        retrieval_source=retrieval_source,
        model=omni.model,
        audio_base64=base64.b64encode(audio_pcm).decode("ascii") if audio_pcm else None,
    )


@router.post("/chat/audio/stream")
async def chat_audio_stream(
    audio: UploadFile = File(...),
    text: str = Form(default=""),
    session_id: str = Form(default="audio"),
    turn_id: str = Form(default="audio-turn"),
) -> StreamingResponse:
    """流式音频问答：通过 SSE 依次返回转写、引用、文本增量和 PCM 分片。"""
    if not omni.api_key:
        raise HTTPException(
            status_code=503,
            detail="DASHSCOPE_API_KEY is not configured",
        )
    wav = await audio.read()
    if not wav:
        raise HTTPException(status_code=400, detail="audio payload is empty")
    if len(wav) > settings.max_audio_bytes:
        raise HTTPException(status_code=413, detail="audio payload exceeds limit")

    async def event_stream():
        """执行一轮语音问答，并在可播放音频产生时立即下发。"""
        started = time.perf_counter()
        question = text.strip()
        citations = []
        retrieval_source = "none"
        answer_parts: list[str] = []
        first_audio_ms: int | None = None
        seq = 0
        # 方案 09 §8.5：路径 A 的阶段埋点，用 perf_counter 计算耗时。
        logger.info("guide_request_start session=%s turn=%s", session_id, turn_id)
        try:
            if not question:
                # 没有前端预先给定的文本时，先调用 Omni 做语音转写。
                question = await omni.transcribe_audio(wav)
                logger.info(
                    "guide_transcript_ms=%d", round((time.perf_counter() - started) * 1000)
                )
            yield _sse(
                {
                    "type": "transcript",
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "text": question,
                }
            )
            # 转写完成后再检索，保证引用与最终问题一致。
            citations, retrieval_source = await retrieve(question)
            logger.info(
                "guide_retrieval_ms=%d source=%s citations=%d",
                round((time.perf_counter() - started) * 1000),
                retrieval_source,
                len(citations),
            )
            yield _sse(
                {
                    "type": "retrieval",
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "source": retrieval_source,
                    "citations": [item.model_dump() for item in citations],
                }
            )
            async for delta in omni.stream_speech(
                question,
                [item.content for item in citations],
            ):
                if delta.text:
                    seq += 1
                    if seq == 1:
                        logger.info(
                            "guide_first_text_ms=%d",
                            round((time.perf_counter() - started) * 1000),
                        )
                    answer_parts.append(delta.text)
                    yield _sse(
                        {
                            "type": "text.delta",
                            "session_id": session_id,
                            "turn_id": turn_id,
                            "seq": seq,
                            "text": delta.text,
                        }
                    )
                if delta.audio_pcm:
                    if first_audio_ms is None:
                        # 首个音频块耗时用于 5 秒语音链路验收。
                        first_audio_ms = round((time.perf_counter() - started) * 1000)
                        logger.info("guide_first_pcm_ms=%d", first_audio_ms)
                    yield _sse(
                        {
                            "type": "audio.chunk",
                            "session_id": session_id,
                            "turn_id": turn_id,
                            "audio": base64.b64encode(delta.audio_pcm).decode("ascii"),
                            "sample_rate": 24000,
                            "format": "pcm_s16le",
                        }
                    )
            total_ms = round((time.perf_counter() - started) * 1000)
            logger.info(
                "guide_done_ms=%d first_audio_ms=%d total_ms=%d",
                total_ms,
                first_audio_ms,
                total_ms,
            )
            store.record_turn(
                session_id=session_id,
                turn_id=turn_id,
                input_mode="voice",
                question=question,
                answer="".join(answer_parts),
                citations=[item.model_dump() for item in citations],
                retrieval_source=retrieval_source,
                model=omni.model,
                first_audio_ms=first_audio_ms,
                total_ms=total_ms,
            )
            yield _sse(
                {
                    "type": "done",
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "first_audio_ms": first_audio_ms,
                    "total_ms": total_ms,
                }
            )
        except asyncio.CancelledError:
            store.record_turn(
                session_id=session_id,
                turn_id=turn_id,
                input_mode="voice",
                question=question or None,
                answer="".join(answer_parts),
                citations=[item.model_dump() for item in citations],
                retrieval_source=retrieval_source,
                model=omni.model,
                first_audio_ms=first_audio_ms,
                total_ms=round((time.perf_counter() - started) * 1000),
                interrupted=True,
            )
            raise
        except (OmniNotConfigured, OmniUpstreamError, ValueError) as exc:
            store.record_turn(
                session_id=session_id,
                turn_id=turn_id,
                input_mode="voice",
                question=question or None,
                answer="".join(answer_parts),
                citations=[item.model_dump() for item in citations],
                retrieval_source=retrieval_source,
                model=omni.model,
                error_code="UPSTREAM_ERROR",
            )
            yield _sse(
                {
                    "type": "error",
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "code": "OMNI_ERROR",
                    "message": str(exc),
                }
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/transcribe", response_model=TranscriptionResponse)
async def transcribe(audio: UploadFile = File(...)) -> TranscriptionResponse:
    """仅执行语音转写，供传统 ASR 回退链路使用。"""
    wav = await audio.read()
    try:
        text = await omni.transcribe_audio(wav)
    except OmniNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (OmniUpstreamError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return TranscriptionResponse(text=text, model=omni.model)
