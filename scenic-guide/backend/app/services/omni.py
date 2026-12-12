"""Qwen3-Omni 的 DashScope OpenAI 兼容适配器。

负责文本流、原生文本+音频流和 WAV 音频转写，并把供应商事件统一转换为
项目内部的 OmniDelta，避免上层直接依赖 DashScope 的响应结构。
"""

from __future__ import annotations

import base64
import io
import json
import wave
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx

from app.config import settings
from app.services.http_client import shared_client


def _silent_wav(milliseconds: int = 120) -> bytes:
    """构造一段极短静音 WAV，用于预热音频输入分支。"""
    rate = 16000
    frames = rate * milliseconds // 1000
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


class OmniNotConfigured(RuntimeError):
    pass


@asynccontextmanager
async def _client_scope(timeout: httpx.Timeout):
    """产出复用的上游客户端，请求结束后归还连接而不是关闭客户端。"""
    yield shared_client("dashscope", timeout)


class OmniUpstreamError(RuntimeError):
    pass


@dataclass(slots=True)
class OmniDelta:
    text: str = ""
    audio_pcm: bytes = b""


class OmniAdapter:
    """Qwen3-Omni adapter for DashScope's OpenAI-compatible Chat Completions API.

    Audio output is a sequence of Base64-encoded 24 kHz mono 16-bit PCM chunks.
    The adapter deliberately keeps the provider protocol at this boundary so the
    browser receives transport-neutral events rather than DashScope payloads.
    """

    def __init__(self) -> None:
        self.model = settings.omni_model
        self.base_url = settings.omni_base_url
        self.api_key = settings.dashscope_api_key
        self.voice = settings.omni_voice
        self.audio_format = settings.omni_audio_format

    async def probe(self) -> bool:
        """仅检查是否配置了 Key；不发起真实网络请求。"""
        return bool(self.api_key)

    async def warmup(self) -> bool:
        """预热上游：打通连接、模型路由与音频输入分支。

        DashScope 的首次请求要额外承担冷启动（实测可达数秒），预热后
        第一轮真实问答的延迟与后续轮次一致。
        """
        if not self.api_key:
            return False
        ok = False
        try:
            async for _ in self._stream_chat(
                [{"role": "user", "content": "hi"}],
                with_audio=False,
            ):
                ok = True
        except Exception:  # noqa: BLE001
            ok = False
        try:
            await self.transcribe_audio(_silent_wav())
            ok = True
        except Exception:  # noqa: BLE001
            pass
        return ok

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise OmniNotConfigured("DASHSCOPE_API_KEY is not configured")
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def _stream(self, payload: dict) -> AsyncIterator[dict]:
        """读取 DashScope 的 SSE 数据行并逐个解析为 JSON 事件。"""
        # 复用长连接：转写与生成两次上游调用共用一条 TCP/TLS，省掉每轮握手。
        timeout = httpx.Timeout(90.0, connect=10.0)
        async with _client_scope(timeout) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", errors="replace")
                    raise OmniUpstreamError(
                        f"DashScope returned HTTP {response.status_code}: {body[:800]}"
                    )

                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        yield json.loads(data)
                    except json.JSONDecodeError:
                        continue

    @staticmethod
    def _context_text(context: list[str] | None) -> str:
        """把检索到的多个片段拼成模型上下文。"""
        return "\n\n".join(context or [])

    @staticmethod
    def _system_prompt(context_text: str) -> str:
        """构造景区导览系统提示，约束模型只依据资料回答并保留精确数字。"""
        base = (
            "你是景区 AI 向导。回答要自然、简洁，适合直接语音播报。"
            "只依据给定资料回答事实问题；资料不足时明确说明不知道，并建议人工服务。"
            "不得编造票价、开放时间、高度、表演场次等精确数字。"
            "遇到时间、票价、高度、数量等事实时，逐字保留资料中的数字、单位和限定词，"
            "不要四舍五入、换算或省略“半”等词。"
        )
        if not context_text:
            return base + "当前没有检索到景区资料，只能回答常识性或引导性问题。"
        return (
            base
            + "\n\n以下是本轮检索到的景区资料，请优先采用并在关键事实上与资料保持一致：\n"
            + context_text
        )

    async def _stream_chat(
        self,
        messages: list[dict],
        *,
        with_audio: bool,
    ) -> AsyncIterator[OmniDelta]:
        """流式调用 Chat Completions，并按需请求文本和音频两种模态。"""
        payload: dict = {
            "model": self.model,
            "stream": True,
            "stream_options": {"include_usage": True},
            "modalities": ["text", "audio"] if with_audio else ["text"],
            "enable_thinking": False,
            "messages": messages,
        }
        if with_audio:
            payload["audio"] = {
                "voice": self.voice,
                "format": self.audio_format,
            }

        async for event in self._stream(payload):
            choices = event.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            text = delta.get("content") or ""
            audio = delta.get("audio") or {}
            audio_data = audio.get("data") if isinstance(audio, dict) else None
            try:
                pcm = base64.b64decode(audio_data) if audio_data else b""
            except (ValueError, TypeError):
                pcm = b""
            if text or pcm:
                yield OmniDelta(text=text, audio_pcm=pcm)

    async def stream_text(
        self,
        prompt: str,
        context: list[str] | None = None,
    ) -> AsyncIterator[str]:
        """只请求文本增量，供普通文字问答使用。"""
        context_text = self._context_text(context)
        async for delta in self._stream_chat(
            [
                {"role": "system", "content": self._system_prompt(context_text)},
                {"role": "user", "content": prompt},
            ],
            with_audio=False,
        ):
            if delta.text:
                yield delta.text

    async def stream_speech(
        self,
        prompt: str,
        context: list[str] | None = None,
    ) -> AsyncIterator[OmniDelta]:
        """同时请求文本和 24 kHz PCM 音频，供低延迟语音链路使用。"""
        context_text = self._context_text(context)
        async for delta in self._stream_chat(
            [
                {"role": "system", "content": self._system_prompt(context_text)},
                {"role": "user", "content": prompt},
            ],
            with_audio=True,
        ):
            yield delta

    async def transcribe_audio(self, wav: bytes) -> str:
        """把 WAV 音频提交给 Omni，只返回规范化后的中文问题文本。"""
        if not wav:
            raise ValueError("audio payload is empty")
        if len(wav) > settings.max_audio_bytes:
            raise ValueError("audio payload exceeds the configured limit")

        encoded = base64.b64encode(wav).decode("ascii")
        prompt = (
            "准确转写这段游客提问。只输出转写后的中文问题，不要解释、不要加引号。"
            "如果听不清，输出“未听清”。景区专有名词包括：灵山大佛、灵山大照壁、"
            "五明桥、九龙灌浴、祥符禅寺、祥符禅钟、阿育王柱、灵山梵宫、佛足坛、"
            "五智门、菩提大道。发音接近这些名称时，优先转写为规范名称。"
        )
        parts: list[str] = []
        async for delta in self._stream_chat(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "input_audio",
                            "input_audio": {
                                "data": f"data:;base64,{encoded}",
                                "format": "wav",
                            },
                        },
                    ],
                }
            ],
            with_audio=False,
        ):
            if delta.text:
                parts.append(delta.text)
        text = "".join(parts).strip().strip("“”\"'")
        if not text:
            raise OmniUpstreamError("Omni returned an empty transcription")
        return text


omni = OmniAdapter()
