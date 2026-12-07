from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import replace

from fastapi.testclient import TestClient

import app.services.omni as omni_module
import app.api.openai_compat as openai_compat_module
from app.config import ROOT
from app.main import app
from app.models.schemas import Citation
from app.services.dify import dify
from app.services.omni import OmniAdapter, OmniDelta, omni
from app.services.store import store


def test_config_root_is_cleanroom_project() -> None:
    assert ROOT.name == "scenic-guide"
    assert (ROOT / "backend").is_dir()


def test_text_chat_returns_citations(monkeypatch) -> None:
    async def fake_retrieve(query: str, top_k: int = 4) -> list[Citation]:
        assert query == "灵山大佛有多高？"
        return [Citation(content="灵山大佛通高88米。", score=0.95, source="景点")]

    async def fake_stream_text(prompt: str, context: list[str] | None = None):
        assert context == ["灵山大佛通高88米。"]
        yield "灵山大佛通高"
        yield "88米。"

    monkeypatch.setattr(dify, "retrieve", fake_retrieve)
    monkeypatch.setattr(omni, "stream_text", fake_stream_text)

    response = TestClient(app).post(
        "/api/chat",
        json={
            "session_id": "s1",
            "turn_id": "t1",
            "text": "灵山大佛有多高？",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "灵山大佛通高88米。"
    assert body["citations"][0]["source"] == "景点"
    stored = TestClient(app).get("/api/admin/conversations").json()
    assert stored["source"] == "local-db"
    assert stored["items"][0]["question"] == "灵山大佛有多高？"


def test_audio_chat_returns_pcm(monkeypatch) -> None:
    async def fake_transcribe(wav: bytes) -> str:
        assert wav.startswith(b"RIFF")
        return "灵山大佛有多高？"

    async def fake_retrieve(query: str, top_k: int = 4) -> list[Citation]:
        return [Citation(content="灵山大佛通高88米。", score=0.95)]

    async def fake_stream_speech(
        prompt: str, context: list[str] | None = None
    ):
        yield OmniDelta(text="灵山大佛通高88米。", audio_pcm=b"\x01\x00\x02\x00")

    monkeypatch.setattr(omni, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(dify, "retrieve", fake_retrieve)
    monkeypatch.setattr(omni, "stream_speech", fake_stream_speech)

    response = TestClient(app).post(
        "/api/chat/audio",
        files={"audio": ("question.wav", b"RIFFtest", "audio/wav")},
        data={"session_id": "s1", "turn_id": "t1"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["question"] == "灵山大佛有多高？"
    assert body["answer"] == "灵山大佛通高88米。"
    assert base64.b64decode(body["audio_base64"]) == b"\x01\x00\x02\x00"
    assert store.turn_count() == 1


def test_streaming_audio_emits_chunks_and_persists_turn(monkeypatch) -> None:
    async def fake_transcribe(wav: bytes) -> str:
        return "灵山大佛有多高？"

    async def fake_retrieve(query: str, top_k: int = 4) -> list[Citation]:
        return [Citation(content="灵山大佛通高88米。", score=0.95, source="景点")]

    async def fake_stream_speech(
        prompt: str, context: list[str] | None = None
    ):
        yield OmniDelta(text="灵山大佛通高", audio_pcm=b"\x01\x00")
        yield OmniDelta(text="88米。", audio_pcm=b"\x02\x00")

    monkeypatch.setattr(omni, "api_key", "test-key")
    monkeypatch.setattr(omni, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(dify, "retrieve", fake_retrieve)
    monkeypatch.setattr(omni, "stream_speech", fake_stream_speech)

    response = TestClient(app).post(
        "/api/chat/audio/stream",
        files={"audio": ("question.wav", b"RIFFtest", "audio/wav")},
        data={"session_id": "stream-s1", "turn_id": "stream-t1"},
    )
    assert response.status_code == 200
    events = [
        json.loads(line[5:].strip())
        for line in response.text.splitlines()
        if line.startswith("data:")
    ]
    types = [item["type"] for item in events]
    assert "transcript" in types
    assert types.count("audio.chunk") == 2
    assert types[-1] == "done"
    stored = store.recent_turns(1)[0]
    assert stored["answer"] == "灵山大佛通高88米。"
    assert stored["first_audio_ms"] is not None


def test_omni_adapter_parses_text_and_audio_chunks(monkeypatch) -> None:
    adapter = OmniAdapter()
    payloads: list[dict] = []

    async def fake_stream(payload: dict):
        payloads.append(payload)
        yield {
            "choices": [
                {
                    "delta": {
                        "content": "欢迎",
                        "audio": {"data": base64.b64encode(b"\x00\x01").decode()},
                    }
                }
            ]
        }

    monkeypatch.setattr(adapter, "_stream", fake_stream)

    async def collect():
        return [item async for item in adapter.stream_speech("你好")]

    result = asyncio.run(collect())
    assert result[0].text == "欢迎"
    assert result[0].audio_pcm == b"\x00\x01"
    assert payloads[0]["modalities"] == ["text", "audio"]
    assert payloads[0]["audio"]["voice"] == "Tina"


def test_audio_limit_is_enforced(monkeypatch) -> None:
    adapter = OmniAdapter()
    monkeypatch.setattr(adapter, "api_key", "test-key")
    monkeypatch.setattr(
        omni_module,
        "settings",
        replace(omni_module.settings, max_audio_bytes=4),
    )

    try:
        asyncio.run(adapter.transcribe_audio(b"12345"))
    except ValueError as exc:
        assert "limit" in str(exc)
    else:
        raise AssertionError("oversized audio should be rejected")


def test_openai_compatible_stream_uses_local_knowledge(monkeypatch) -> None:
    async def fake_retrieve(query: str, top_k: int = 4) -> tuple[list[Citation], str]:
        assert query == "灵山大佛有多高？"
        return (
            [Citation(content="灵山大佛通高88米。", score=0.95, source="景点")],
            "local",
        )

    monkeypatch.setattr(openai_compat_module, "retrieve", fake_retrieve)
    monkeypatch.setattr(omni, "api_key", "")

    response = TestClient(app).post(
        "/v1/chat/completions",
        json={
            "model": "scenic-guide",
            "stream": True,
            "messages": [{"role": "user", "content": "灵山大佛有多高？"}],
        },
    )
    assert response.status_code == 200
    assert "[DONE]" in response.text
    chunks = [
        json.loads(line[5:].strip())
        for line in response.text.splitlines()
        if line.startswith("data:") and line[5:].strip() != "[DONE]"
    ]
    answer = "".join(
        choice["delta"].get("content", "")
        for chunk in chunks
        for choice in chunk["choices"]
    )
    assert "88米" in answer
    stored = store.recent_turns(1)[0]
    assert stored["question"] == "灵山大佛有多高？"
    assert "88米" in stored["answer"]


def test_fallback_prefers_numeric_height_evidence() -> None:
    citations = [
        Citation(
            content="灵山大佛：讲解佛像手印的佛教含义与216级台阶的文化寓意。",
            score=0.99,
            source="讲解词",
        ),
        Citation(
            content="佛手广场：天下第一掌为灵山大佛右手复制，高11.7米，宽5.5米。",
            score=0.91,
            source="景点事实表",
        ),
        Citation(
            content=(
                "灵山大佛：世界最高露天青铜释迦牟尼立像\n"
                "通高88米（佛体79米，莲花瓣9米），总高101.5米。"
            ),
            score=0.83,
            source="景点事实表",
        ),
    ]

    answer = openai_compat_module._fallback_answer("灵山大佛有多高？", citations)

    assert "88米" in answer
    assert "手印" not in answer
