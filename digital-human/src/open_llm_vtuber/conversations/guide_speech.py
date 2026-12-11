"""数字人语音低延迟桥接。

该模块把浏览器麦克风的 PCM 音频封装成 WAV，提交给景区网关的
/api/chat/audio/stream；随后解析 SSE 中的转写、文本增量和音频分片，
按小批次转成可播放 WAV 推送给前端，从而降低首音频等待时间。
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import time
import uuid
import wave
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import numpy as np
from loguru import logger

from ..agent.output_types import Actions, DisplayText


DEFAULT_STREAM_URL = "http://127.0.0.1:8000/api/chat/audio/stream"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class GuideSpeechSettings:
    """语音桥接开关、超时和音频批次大小配置。"""

    enabled: bool = True
    url: str = DEFAULT_STREAM_URL
    connect_timeout: float = 1.5
    read_timeout: float = 35.0
    first_audio_timeout: float = 8.0
    first_batch_ms: int = 300
    batch_ms: int = 500

    @classmethod
    def from_env(cls) -> "GuideSpeechSettings":
        """从环境变量加载桥接配置，便于现场调整超时和批次大小。"""
        return cls(
            enabled=_env_bool("GUIDE_AUDIO_STREAM_ENABLED", True),
            url=(
                os.getenv("GUIDE_AUDIO_STREAM_URL", DEFAULT_STREAM_URL).strip()
                or DEFAULT_STREAM_URL
            ),
            connect_timeout=float(
                os.getenv("GUIDE_AUDIO_CONNECT_TIMEOUT", "1.5")
            ),
            read_timeout=float(os.getenv("GUIDE_AUDIO_READ_TIMEOUT", "35")),
            first_audio_timeout=float(
                os.getenv("GUIDE_AUDIO_FIRST_AUDIO_TIMEOUT", "8")
            ),
            first_batch_ms=int(os.getenv("GUIDE_AUDIO_FIRST_BATCH_MS", "300")),
            batch_ms=int(os.getenv("GUIDE_AUDIO_BATCH_MS", "500")),
        )


@dataclass
class GuideSpeechResult:
    """一次网关语音桥接的结果。

    handled 表示已经向浏览器发送可播放音频；为 false 时，调用方仍可复用
    transcript 或 answer，回退到传统 ASR + Agent + TTS 链路。
    """

    handled: bool
    transcript: str = ""
    answer: str = ""
    first_audio_ms: int | None = None
    error: str | None = None
    transcription_sent: bool = False
    audio_sent: bool = False


class GuideSpeechError(RuntimeError):
    pass


def enable_guide_speech() -> bool:
    """判断是否启用网关原生语音桥接。"""
    return GuideSpeechSettings.from_env().enabled


def numpy_to_wav(audio: np.ndarray, sample_rate: int = 16000) -> bytes:
    """把 [-1, 1] 浮点音频转换为 16-bit PCM WAV。"""
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    samples = np.nan_to_num(samples, nan=0.0, posinf=1.0, neginf=-1.0)
    samples = np.clip(samples, -1.0, 1.0)
    pcm = (samples * 32767).astype("<i2").tobytes()
    return pcm_to_wav(pcm, sample_rate=sample_rate)


def pcm_to_wav(
    pcm: bytes,
    *,
    sample_rate: int = 24000,
    channels: int = 1,
    sample_width: int = 2,
) -> bytes:
    """把裸 PCM 数据封装成 WAV，默认单声道 24 kHz 16-bit。"""
    if sample_width != 2:
        raise ValueError("only 16-bit PCM is supported")
    if len(pcm) % (sample_width * channels):
        pcm = pcm[: len(pcm) - (len(pcm) % (sample_width * channels))]
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(sample_width)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


def _volume_levels(
    pcm: bytes,
    *,
    sample_rate: int,
    sample_width: int = 2,
    chunk_ms: int = 20,
) -> list[float]:
    """按 20 ms 窗口计算归一化音量，供前端口型和波形动画使用。"""
    if sample_width != 2 or not pcm:
        return []
    usable = len(pcm) - (len(pcm) % 2)
    if usable <= 0:
        return []
    samples = np.frombuffer(pcm[:usable], dtype="<i2").astype(np.float32) / 32768.0
    chunk_samples = max(1, int(sample_rate * chunk_ms / 1000))
    levels: list[float] = []
    for offset in range(0, samples.size, chunk_samples):
        block = samples[offset : offset + chunk_samples]
        if block.size:
            levels.append(float(np.sqrt(np.mean(np.square(block)))))
    peak = max(levels, default=0.0)
    if peak <= 0:
        return [0.0 for _ in levels]
    return [round(min(1.0, level / peak), 3) for level in levels]


def _wav_pcm(raw: bytes) -> tuple[bytes, int, int, int] | None:
    """解析 WAV 头并返回 PCM 数据、采样率、声道数和位宽。"""
    if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        return None
    try:
        with wave.open(io.BytesIO(raw), "rb") as wav:
            channels = wav.getnchannels()
            sample_rate = wav.getframerate()
            sample_width = wav.getsampwidth()
            return wav.readframes(wav.getnframes()), sample_rate, channels, sample_width
    except (wave.Error, EOFError):
        if len(raw) <= 44:
            return b"", 24000, 1, 2
        return raw[44:], 24000, 1, 2


@dataclass
class PcmChunkDecoder:
    """把网关下发的音频块统一解码为 16-bit 单声道 PCM。"""

    sample_rate: int = 24000
    channels: int = 1
    sample_width: int = 2
    format_name: str = "unknown"

    def decode(
        self,
        payload: str,
        *,
        format_hint: str | None = None,
        sample_rate_hint: int | None = None,
    ) -> bytes:
        """解码 Base64 音频块，兼容完整 WAV 和裸 PCM 两种传输形式。"""
        try:
            raw = base64.b64decode(payload, validate=False)
        except (ValueError, TypeError) as exc:
            raise GuideSpeechError("invalid base64 audio chunk") from exc
        if not raw:
            return b""

        if sample_rate_hint:
            try:
                hinted_rate = int(sample_rate_hint)
            except (TypeError, ValueError):
                hinted_rate = 0
            if 8000 <= hinted_rate <= 96000:
                self.sample_rate = hinted_rate

        parsed_wav = _wav_pcm(raw)
        if parsed_wav is not None:
            pcm, sample_rate, channels, sample_width = parsed_wav
            if channels != 1 or sample_width != 2:
                raise GuideSpeechError(
                    "expected mono 16-bit WAV, got "
                    f"{channels} channels / {sample_width * 8} bit"
                )
            self.sample_rate = sample_rate
            self.channels = channels
            self.sample_width = sample_width
            self.format_name = "wav"
            return pcm

        hint = (format_hint or "").strip().lower()
        if hint and hint not in {
            "pcm",
            "pcm_s16le",
            "s16le",
            "audio/pcm",
            "wav",
        }:
            raise GuideSpeechError(f"unsupported guide audio format: {format_hint}")
        self.channels = 1
        self.sample_width = 2
        self.format_name = "pcm_s16le"
        if len(raw) % 2:
            raw = raw[:-1]
        return raw


@dataclass
class WavBatchBuilder:
    """把连续 PCM 切成适合浏览器尽快播放的 WAV 批次。

    首批默认 300 ms，后续 500 ms；首批更小是为了尽快触发播放。
    """

    sample_rate: int = 24000
    first_batch_ms: int = 300
    batch_ms: int = 500
    _pending: bytearray = field(default_factory=bytearray)
    _first_batch: bool = True

    def _target_bytes(self) -> int:
        duration_ms = self.first_batch_ms if self._first_batch else self.batch_ms
        target = int(self.sample_rate * (duration_ms / 1000) * 2)
        return max(2, target - (target % 2))

    def push(self, pcm: bytes) -> list[bytes]:
        """追加 PCM，并在达到目标批次大小时切出可播放数据。"""
        if not pcm:
            return []
        self._pending.extend(pcm)
        batches: list[bytes] = []
        while len(self._pending) >= self._target_bytes():
            batches.append(self._emit(self._target_bytes()))
        return batches

    def flush(self) -> bytes | None:
        """在流结束时输出剩余的不足一个完整批次的数据。"""
        size = len(self._pending) - (len(self._pending) % 2)
        if size <= 0:
            self._pending.clear()
            return None
        return self._emit(size)

    def _emit(self, size: int) -> bytes:
        batch = bytes(self._pending[:size])
        del self._pending[:size]
        self._first_batch = False
        return batch


async def _iter_sse_events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    """解析网关返回的 SSE 数据，只产出合法 JSON 事件。"""
    data_lines: list[str] = []
    async for line in response.aiter_lines():
        if line == "":
            if not data_lines:
                continue
            raw = "\n".join(data_lines).strip()
            data_lines.clear()
            if not raw or raw == "[DONE]":
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                logger.warning(f"Skipping malformed guide SSE payload: {raw[:200]}")
                continue
            if isinstance(event, dict):
                yield event
            continue
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())

    if data_lines:
        raw = "\n".join(data_lines).strip()
        if raw and raw != "[DONE]":
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                return
            if isinstance(event, dict):
                yield event


async def _send_audio_batch(
    websocket_send: Callable[[str], Awaitable[None]],
    *,
    pcm: bytes,
    sample_rate: int,
    display_text: DisplayText | None,
    actions: Actions | None,
) -> None:
    """把一小段 PCM 封装为 WAV 并通过 WebSocket 发给数字人前端。"""
    if not pcm:
        return
    payload = {
        "type": "audio",
        "audio": base64.b64encode(
            pcm_to_wav(pcm, sample_rate=sample_rate)
        ).decode("ascii"),
        "volumes": _volume_levels(pcm, sample_rate=sample_rate),
        "slice_length": 20,
        "display_text": display_text.to_dict() if display_text else None,
        "actions": actions.to_dict() if actions else None,
        "forwarded": False,
    }
    await websocket_send(json.dumps(payload, ensure_ascii=False))


async def stream_guide_audio(
    *,
    user_input: np.ndarray,
    websocket_send: Callable[[str], Awaitable[None]],
    context: Any,
    client_uid: str,
    metadata: dict[str, Any] | None = None,
    settings: GuideSpeechSettings | None = None,
) -> GuideSpeechResult:
    """执行一次端到端语音桥接并返回可复用结果。

    流程：麦克风数组 -> WAV 上传 -> 解析 SSE -> 文本字幕 -> 音频批次
    -> WebSocket 播放。任何阶段失败都由调用方决定是否回退传统链路。
    """
    settings = settings or GuideSpeechSettings.from_env()
    if not settings.enabled:
        return GuideSpeechResult(handled=False, error="guide speech disabled")
    if user_input.size == 0:
        return GuideSpeechResult(handled=False, error="empty audio input")

    # 首音频窗口从录音结束开始计时，用于 5 秒验收。
    started = time.perf_counter()
    first_audio_deadline = started + settings.first_audio_timeout
    # 麦克风数据统一转为 16 kHz WAV，符合网关转写接口约定。
    wav = numpy_to_wav(user_input)
    decoder = PcmChunkDecoder()
    builder = WavBatchBuilder(
        first_batch_ms=settings.first_batch_ms,
        batch_ms=settings.batch_ms,
    )
    transcript = ""
    answer = ""
    first_audio_ms: int | None = None
    transcription_sent = False
    audio_sent = False
    turn_id = f"avatar-{uuid.uuid4().hex[:12]}"

    async def emit_batch(pcm: bytes) -> None:
        """发送一个音频批次；首批同时附带字幕和 Live2D 动作。"""
        nonlocal first_audio_ms, audio_sent
        first = not audio_sent
        display_text = None
        actions = None
        if first:
            display_text = DisplayText(
                text=(answer or transcript or "正在为您讲解。").strip(),
                name=context.character_config.character_name,
                avatar=context.character_config.avatar,
            )
            actions = Actions()
        await _send_audio_batch(
            websocket_send,
            pcm=pcm,
            sample_rate=builder.sample_rate or decoder.sample_rate,
            display_text=display_text,
            actions=actions,
        )
        if first:
            audio_sent = True
            first_audio_ms = round((time.perf_counter() - started) * 1000)
            logger.info(
                f"Guide audio first WAV sent in {first_audio_ms} ms "
                f"({decoder.format_name}, {builder.sample_rate} Hz)"
            )

    try:
        timeout = httpx.Timeout(
            settings.read_timeout,
            connect=settings.connect_timeout,
        )
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST",
                settings.url,
                files={"audio": ("question.wav", wav, "audio/wav")},
                data={
                    "session_id": client_uid,
                    "turn_id": turn_id,
                },
            ) as response:
                if response.status_code >= 400:
                    detail = (await response.aread()).decode(
                        "utf-8", errors="replace"
                    )
                    raise GuideSpeechError(
                        f"guide stream returned HTTP {response.status_code}: "
                        f"{detail[:300]}"
                    )

                events = _iter_sse_events(response).__aiter__()
                while True:
                    now = time.perf_counter()
                    wait_timeout = (
                        settings.read_timeout
                        if audio_sent
                        else first_audio_deadline - now
                    )
                    if wait_timeout <= 0:
                        raise GuideSpeechError(
                            "no guide audio within the first-audio window"
                        )
                    try:
                        event = await asyncio.wait_for(
                            events.__anext__(), timeout=wait_timeout
                        )
                    except StopAsyncIteration:
                        break

                    event_type = event.get("type")
                    if event_type == "transcript":
                        # 转写结果先回传前端，让游客立即看到识别出的问题。
                        transcript = str(event.get("text") or "").strip()
                        if transcript:
                            await websocket_send(
                                json.dumps(
                                    {
                                        "type": "user-input-transcription",
                                        "text": transcript,
                                    },
                                    ensure_ascii=False,
                                )
                            )
                            transcription_sent = True
                    elif event_type == "text.delta":
                        # 文本增量用于实时字幕，不等待整段回答生成完成。
                        text = str(event.get("text") or "")
                        if text:
                            answer += text
                            await websocket_send(
                                json.dumps(
                                    {"type": "full-text", "text": answer},
                                    ensure_ascii=False,
                                )
                            )
                    elif event_type == "audio.chunk":
                        # 音频分片按 300/500 ms 重新打包，尽快开始播放。
                        audio_payload = str(event.get("audio") or "")
                        if not audio_payload:
                            continue
                        pcm = decoder.decode(
                            audio_payload,
                            format_hint=str(event.get("format") or ""),
                            sample_rate_hint=event.get("sample_rate"),
                        )
                        builder.sample_rate = decoder.sample_rate
                        for batch in builder.push(pcm):
                            await emit_batch(batch)
                    elif event_type == "error":
                        message = str(event.get("message") or "guide stream error")
                        if audio_sent:
                            raise GuideSpeechError(message)
                        return GuideSpeechResult(
                            handled=False,
                            transcript=transcript,
                            answer=answer,
                            error=message,
                            transcription_sent=transcription_sent,
                        )

                # 输出最后不足一个批次的尾音。
                remaining = builder.flush()
                if remaining:
                    await emit_batch(remaining)

        if not audio_sent:
            return GuideSpeechResult(
                handled=False,
                transcript=transcript,
                answer=answer,
                error="guide stream produced no audio",
                transcription_sent=transcription_sent,
            )

        if transcript and not (metadata and metadata.get("skip_history", False)):
            logger.info(f"Guide transcript: {transcript}")

        return GuideSpeechResult(
            handled=True,
            transcript=transcript,
            answer=answer,
            first_audio_ms=first_audio_ms,
            transcription_sent=transcription_sent,
            audio_sent=audio_sent,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # 已经播放过音频时只通知前端中断；否则返回未处理，交给上层回退。
        message = f"{type(exc).__name__}: {exc}"
        logger.warning(f"Guide audio stream failed: {message}")
        if audio_sent:
            try:
                await websocket_send(
                    json.dumps(
                        {
                            "type": "error",
                            "message": f"数字人语音流中断：{message}",
                        },
                        ensure_ascii=False,
                    )
                )
            except Exception:
                logger.debug("Client disconnected before the stream error was sent")
        return GuideSpeechResult(
            handled=audio_sent,
            transcript=transcript,
            answer=answer,
            first_audio_ms=first_audio_ms,
            error=message,
            transcription_sent=transcription_sent,
            audio_sent=audio_sent,
        )
