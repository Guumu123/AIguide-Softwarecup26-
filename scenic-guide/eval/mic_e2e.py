# -*- coding: utf-8 -*-
"""按前端真实协议模拟浏览器麦克风：把 PCM 分片经 WebSocket 送给数字人并核对回传。

用法：
  digital-human\.venv\Scripts\python.exe scenic-guide\eval\mic_e2e.py \
    --wav scenic-guide\eval\p0_audio\q001.wav

协议依据：前端 Open-LLM-VTuber 的 useSendAudio 按 4096 采样点切片发送
{"type":"mic-audio-data","audio":[...]}，结束后发送 {"type":"mic-audio-end"}。
"""
from __future__ import annotations

import argparse
import asyncio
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


async def run(url: str, wav_path: str, chunk_ms: int, keep_open: float) -> None:
    """投喂音频并打印服务端回包，最后汇总首音频延迟与落库口径。"""
    pcm, rate = read_wav_pcm(wav_path)
    total = len(pcm) // 2
    step = max(1, int(rate * chunk_ms / 1000))
    frames = [pcm[i * 2:(i + step) * 2] for i in range(0, total, step)]
    async with websockets.connect(url, max_size=None) as websocket:
        for _ in range(4):
            message = json.loads(await asyncio.wait_for(websocket.recv(), 10))
            print("recv", message.get("type"))

        started = time.perf_counter()
        for frame in frames:
            samples = struct.unpack("<%dh" % (len(frame) // 2), frame)
            floats = [s / 32768.0 for s in samples]
            await websocket.send(json.dumps({"type": "mic-audio-data", "audio": floats}))
            await asyncio.sleep(chunk_ms / 1000.0)
        sent_ms = round((time.perf_counter() - started) * 1000)
        print(
            "sent mic-audio-data chunks=%d pcm_bytes=%d rate=%d in %dms"
            % (len(frames), len(pcm), rate, sent_ms),
        )
        await websocket.send(json.dumps({"type": "mic-audio-end"}))
        print("sent mic-audio-end")

        deadline = time.monotonic() + 120
        audio_chunks = 0
        first_audio_ms = None
        transcript = ""
        answer = ""
        while time.monotonic() < deadline:
            message = json.loads(
                await asyncio.wait_for(websocket.recv(), deadline - time.monotonic())
            )
            kind = message.get("type")
            if kind == "user-input-transcription":
                transcript = message.get("text", "")
                print("recv user-input-transcription:", transcript)
            elif kind == "full-text":
                answer = message.get("text", "")
                print("recv full-text:", answer[:120])
            elif kind == "audio":
                audio_chunks += 1
                payload = message.get("audio") or ""
                if first_audio_ms is None:
                    first_audio_ms = round((time.perf_counter() - started) * 1000)
                    print(
                        "recv audio #%d b64len=%d FIRST_AUDIO_AT=%dms"
                        % (audio_chunks, len(payload), first_audio_ms),
                    )
                    display = message.get("display_text") or {}
                    if display.get("text"):
                        print("   display_text:", display["text"][:80])
                if audio_chunks >= 3 and keep_open <= 0:
                    break
                if first_audio_ms is not None and keep_open > 0:
                    # 收到首包后按需多留一会儿，确认服务端不会把本轮记为 interrupted。
                    await asyncio.sleep(keep_open)
                    break
            elif kind == "error":
                raise RuntimeError(message.get("message"))
            else:
                print("recv", kind)

        print(
            "RESULT transcript=%r answer=%r audio_chunks=%d first_audio_ms=%s"
            % (transcript, answer[:80], audio_chunks, first_audio_ms),
        )
        if audio_chunks == 0:
            raise RuntimeError("未收到音频分片")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:12393/client-ws")
    parser.add_argument("--wav", required=True, help="16 kHz 单声道 16-bit WAV 样本")
    parser.add_argument("--chunk-ms", type=int, default=100, help="每片时长，对应前端分片节奏")
    parser.add_argument("--keep-open", type=float, default=0.0, help="收完音频后额外保持连接的秒数")
    args = parser.parse_args()
    asyncio.run(run(args.url, args.wav, args.chunk_ms, args.keep_open))


if __name__ == "__main__":
    main()