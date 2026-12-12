# -*- coding: utf-8 -*-
"""直连网关 /api/chat/audio/stream，逐条打印 SSE 事件时间线。

用途：绕过数字人外壳，单独测量「网关原生语音桥接」这一跳的耗时构成
（转写 / 检索 / 首个音频块 / done），用于核对首音频的验收口径。

用法：
  scenic-guide\backend\.venv\Scripts\python.exe scenic-guide\eval\guide_stream_probe.py \
    --url http://127.0.0.1:8000/api/chat/audio/stream \
    --wav scenic-guide\eval\p0_audio\q001.wav
"""
from __future__ import annotations

import argparse
import json
import time
import uuid

import httpx


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000/api/chat/audio/stream")
    parser.add_argument("--wav", required=True, help="16 kHz 单声道 16-bit WAV 样本")
    parser.add_argument("--session-id", default="")
    parser.add_argument("--turn-id", default="")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    with open(args.wav, "rb") as handle:
        payload = handle.read()

    session_id = args.session_id or "probe-%s" % uuid.uuid4().hex[:8]
    turn_id = args.turn_id or "probe-turn-%s" % uuid.uuid4().hex[:8]
    print("POST %s" % args.url)
    print(
        "wav=%s bytes=%d session=%s turn=%s"
        % (args.wav, len(payload), session_id, turn_id)
    )

    started = time.perf_counter()
    first_audio_at = None
    audio_chunks = 0
    audio_bytes = 0

    with httpx.Client(timeout=httpx.Timeout(120.0, connect=5.0)) as client:
        with client.stream(
            "POST",
            args.url,
            files={"audio": ("question.wav", payload, "audio/wav")},
            data={"session_id": session_id, "turn_id": turn_id},
        ) as response:
            print("HTTP %s" % response.status_code)
            for line in response.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw or raw == "[DONE]":
                    continue
                event = json.loads(raw)
                elapsed = round((time.perf_counter() - started) * 1000)
                kind = event.get("type")
                detail = ""
                if kind == "transcript":
                    detail = "text=%r" % event.get("text")
                elif kind == "retrieval":
                    citations = event.get("citations") or []
                    detail = "source=%s citations=%d" % (event.get("source"), len(citations))
                    for item in citations[:2]:
                        detail += " | %s" % str(item.get("content", ""))[:48].replace("\n", " ")
                elif kind == "text.delta":
                    detail = "text=%r" % str(event.get("text") or "")[:40]
                elif kind == "audio.chunk":
                    blob = event.get("audio") or ""
                    audio_chunks += 1
                    audio_bytes += len(blob)
                    detail = "b64len=%d rate=%s fmt=%s" % (
                        len(blob),
                        event.get("sample_rate"),
                        event.get("format"),
                    )
                    if first_audio_at is None:
                        first_audio_at = elapsed
                elif kind == "done":
                    detail = "first_audio_ms=%s total_ms=%s" % (
                        event.get("first_audio_ms"),
                        event.get("total_ms"),
                    )
                elif kind == "error":
                    detail = "message=%r" % event.get("message")
                print("%7dms %-14s %s" % (elapsed, kind, detail))

    print(
        "SUMMARY first_audio_at=%sms audio_chunks=%d b64_total=%d wall=%dms"
        % (
            first_audio_at,
            audio_chunks,
            audio_bytes,
            round((time.perf_counter() - started) * 1000),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
