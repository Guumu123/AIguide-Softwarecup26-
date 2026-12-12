# -*- coding: utf-8 -*-
"""浏览器麦克风链路的增强探针：逐条记录时间戳并解码音频包头。

与 mic_e2e.py 的差异：
1. 收到首包后不立刻断开，改为「静默 N 秒」或 60 秒上限后收尾，
   让网关侧那一轮能正常走完并落库（interrupted=0）；
2. 解码每个 audio 包的 WAV 头（采样率/声道/位宽/时长），
   以便区分「网关桥接的 300/500 ms 分批」与「回退链路的整段 TTS」；
3. 打印完整消息时间线，用于核对首音频的多种口径。

用法：
  digital-human\.venv\Scripts\python.exe scenic-guide\eval\mic_e2e_probe.py \
    --wav scenic-guide\eval\p0_audio\q001.wav --idle-seconds 5
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import struct
import time
import wave

import websockets


def read_wav_pcm(path: str) -> tuple[bytes, int]:
    """读取单声道 16-bit WAV 的 PCM 与采样率。"""
    with wave.open(path, "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError("需要单声道 16-bit WAV")
        return wav.readframes(wav.getnframes()), wav.getframerate()


def describe_wav(raw: bytes) -> str:
    """返回 WAV 头信息；解析失败时退回字节数描述。"""
    try:
        with wave.open(io.BytesIO(raw), "rb") as wav:
            rate = wav.getframerate()
            frames = wav.getnframes()
            return "wav rate=%d ch=%d bits=%d frames=%d dur=%dms" % (
                rate,
                wav.getnchannels(),
                wav.getsampwidth() * 8,
                frames,
                round(frames / float(rate) * 1000),
            )
    except Exception as exc:  # noqa: BLE001
        return "not-wav(%s) bytes=%d" % (type(exc).__name__, len(raw))


async def run(url: str, wav_path: str, chunk_ms: int, idle_seconds: float) -> None:
    """投喂音频并打印服务端回包，最后汇总首音频延迟与音频总时长。"""
    pcm, rate = read_wav_pcm(wav_path)
    total = len(pcm) // 2
    step = max(1, int(rate * chunk_ms / 1000))
    frames = [pcm[i * 2:(i + step) * 2] for i in range(0, total, step)]
    print("wav=%s pcm_bytes=%d rate=%d chunks=%d" % (wav_path, len(pcm), rate, len(frames)))

    async with websockets.connect(url, max_size=None) as websocket:
        for _ in range(4):
            message = json.loads(await asyncio.wait_for(websocket.recv(), 10))
            print("  pre  %-26s %s" % (message.get("type"), message.get("text", "")))

        started = time.perf_counter()
        for frame in frames:
            samples = struct.unpack("<%dh" % (len(frame) // 2), frame)
            floats = [s / 32768.0 for s in samples]
            await websocket.send(json.dumps({"type": "mic-audio-data", "audio": floats}))
            await asyncio.sleep(chunk_ms / 1000.0)
        sent_ms = round((time.perf_counter() - started) * 1000)
        print("  sent  mic-audio-data chunks=%d in %dms" % (len(frames), sent_ms))
        await websocket.send(json.dumps({"type": "mic-audio-end"}))

        deadline = time.monotonic() + 60
        idle_deadline = None
        audio_chunks = 0
        audio_ms = 0
        first_audio_ms = None
        transcript = ""
        answer = ""
        while time.monotonic() < deadline:
            wait = min(deadline - time.monotonic(), idle_seconds if idle_deadline else 3.0)
            try:
                raw_text = await asyncio.wait_for(websocket.recv(), max(0.5, wait))
            except asyncio.TimeoutError:
                if idle_deadline is not None:
                    break
                continue
            try:
                message = json.loads(raw_text)
            except (TypeError, ValueError):
                message = raw_text
            elapsed = round((time.perf_counter() - started) * 1000)
            idle_deadline = time.monotonic() + idle_seconds
            if not isinstance(message, dict):
                print("  %6dms %-26s %r" % (elapsed, "raw-text", str(message)[:60]))
                continue
            kind = message.get("type")
            if kind == "user-input-transcription":
                transcript = message.get("text", "")
                print("  %6dms %-26s %r" % (elapsed, kind, transcript))
            elif kind == "full-text":
                answer = message.get("text", "")
                print("  %6dms %-26s %r" % (elapsed, kind, answer[:90]))
            elif kind == "audio":
                audio_chunks += 1
                blob = message.get("audio") or ""
                raw = base64.b64decode(blob)
                info = describe_wav(raw)
                try:
                    with wave.open(io.BytesIO(raw), "rb") as wav:
                        audio_ms += round(wav.getnframes() / float(wav.getframerate()) * 1000)
                except Exception:  # noqa: BLE001
                    pass
                if first_audio_ms is None:
                    first_audio_ms = elapsed
                    display = message.get("display_text") or {}
                    print(
                        "  %6dms %-26s #%d b64len=%d %s display=%r"
                        % (
                            elapsed,
                            kind,
                            audio_chunks,
                            len(blob),
                            info,
                            str(display.get("text") or "")[:40],
                        )
                    )
                else:
                    print(
                        "  %6dms %-26s #%d b64len=%d %s"
                        % (elapsed, kind, audio_chunks, len(blob), info)
                    )
            elif kind == "error":
                print("  %6dms %-26s %r" % (elapsed, kind, message.get("message")))
                break
            else:
                print("  %6dms %-26s" % (elapsed, kind))

        print(
            "SUMMARY transcript=%r answer=%r audio_chunks=%d audio_ms=%d first_audio_ms=%s"
            % (transcript, answer[:120], audio_chunks, audio_ms, first_audio_ms)
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:12393/client-ws")
    parser.add_argument("--wav", required=True, help="16 kHz 单声道 16-bit WAV 样本")
    parser.add_argument("--chunk-ms", type=int, default=100, help="每片时长，对应前端分片节奏")
    parser.add_argument(
        "--idle-seconds",
        type=float,
        default=5.0,
        help="最后一次回包后继续保持连接的秒数，0 表示收到首包即收尾",
    )
    args = parser.parse_args()
    asyncio.run(run(args.url, args.wav, args.chunk_ms, args.idle_seconds))


if __name__ == "__main__":
    main()
