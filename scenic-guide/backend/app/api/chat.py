import base64
import asyncio
import json
import time

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.config import settings
from app.models.schemas import ChatRequest, ChatResponse, TranscriptionResponse
from app.services.omni import OmniNotConfigured, OmniUpstreamError, omni
from app.services.retrieval import retrieve
from app.services.store import store


router = APIRouter()


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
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
        started = time.perf_counter()
        question = text.strip()
        citations = []
        retrieval_source = "none"
        answer_parts: list[str] = []
        first_audio_ms: int | None = None
        seq = 0
        try:
            if not question:
                question = await omni.transcribe_audio(wav)
            yield _sse(
                {
                    "type": "transcript",
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "text": question,
                }
            )
            citations, retrieval_source = await retrieve(question)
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
                        first_audio_ms = round((time.perf_counter() - started) * 1000)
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
    wav = await audio.read()
    try:
        text = await omni.transcribe_audio(wav)
    except OmniNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (OmniUpstreamError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return TranscriptionResponse(text=text, model=omni.model)
