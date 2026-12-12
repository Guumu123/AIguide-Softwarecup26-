# -*- coding: utf-8 -*-
"""10 题语音质量回归：核对转写文本、答案事实、音频分片与合成收尾。

按前端真实协议（`mic-audio-data` → `mic-audio-end`）把 10 段真实人声投喂给数字人，
逐题检查：
1. 转写文本是否包含每组关键词（允许同音不同写法的多选一）；
2. 回答文本是否包含每组答案事实；
3. 是否收到音频分片；
4. 是否收到 `backend-synth-complete` 收尾信号。

用法：
  digital-human\.venv\Scripts\python.exe scenic-guide\eval\voice_regression.py `
    --questions scenic-guide\eval\p0_voice_questions.json `
    --audio-dir scenic-guide\eval\p0_audio `
    --output scenic-guide\eval\reports\voice-regression-improved-20261212.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import struct
import time
import wave
from pathlib import Path

import websockets


def read_wav_pcm(path: Path) -> tuple[bytes, int]:
    """读取单声道 16-bit WAV 的 PCM 与采样率。"""
    with wave.open(str(path), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError("需要单声道 16-bit WAV")
        return wav.readframes(wav.getnframes()), wav.getframerate()


def groups_present(text: str, groups: list[list[str]]) -> bool:
    """每个关键词组里命中任意一个写法即算通过。"""
    return all(any(item in text for item in group) for group in groups)


def missing_groups(text: str, groups: list[list[str]]) -> list[list[str]]:
    """返回未命中的关键词组，便于定位失败原因。"""
    return [group for group in groups if not any(item in text for item in group)]


async def ask(
    url: str,
    wav_path: Path,
    chunk_ms: int,
    idle_seconds: float,
    timeout: float,
) -> dict:
    """投喂一段音频并收集转写、回答、音频分片与收尾信号。"""
    pcm, rate = read_wav_pcm(wav_path)
    step = max(1, int(rate * chunk_ms / 1000))
    frames = [pcm[i * 2:(i + step) * 2] for i in range(0, len(pcm) // 2, step)]

    result = {
        "transcript": "",
        "answer": "",
        "audio_chunks": 0,
        "completed": False,
        "first_audio_ms": None,
        "total_ms": None,
        "error": None,
    }

    async with websockets.connect(url, max_size=None) as websocket:
        for _ in range(4):
            await asyncio.wait_for(websocket.recv(), 10)
        started = time.perf_counter()
        for frame in frames:
            samples = struct.unpack("<%dh" % (len(frame) // 2), frame)
            floats = [s / 32768.0 for s in samples]
            await websocket.send(json.dumps({"type": "mic-audio-data", "audio": floats}))
            await asyncio.sleep(chunk_ms / 1000.0)
        await websocket.send(json.dumps({"type": "mic-audio-end"}))

        deadline = time.monotonic() + timeout
        idle_deadline = None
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
                continue
            if not isinstance(message, dict):
                continue
            idle_deadline = time.monotonic() + idle_seconds
            kind = message.get("type")
            elapsed = round((time.perf_counter() - started) * 1000)
            if kind == "user-input-transcription":
                result["transcript"] = message.get("text", "")
            elif kind == "full-text":
                result["answer"] = message.get("text", "")
            elif kind == "audio":
                result["audio_chunks"] += 1
                if result["first_audio_ms"] is None:
                    result["first_audio_ms"] = elapsed
            elif kind == "backend-synth-complete":
                result["completed"] = True
                result["total_ms"] = elapsed
                break
            elif kind == "error":
                result["error"] = message.get("message")
                break
    return result


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:12393/client-ws")
    parser.add_argument("--questions", default="scenic-guide/eval/p0_voice_questions.json")
    parser.add_argument("--audio-dir", default="scenic-guide/eval/p0_audio")
    parser.add_argument("--output", default="")
    parser.add_argument("--chunk-ms", type=int, default=100)
    parser.add_argument("--idle-seconds", type=float, default=4.0)
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()

    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    audio_dir = Path(args.audio_dir)

    results = []
    passed = 0
    for item in questions:
        wav_path = audio_dir / ("%s.wav" % item["id"])
        if not wav_path.exists():
            results.append({"id": item["id"], "question": item["question"], "passed": False,
                            "error": "缺少样本 %s" % wav_path.name})
            continue
        outcome = await ask(args.url, wav_path, args.chunk_ms, args.idle_seconds, args.timeout)
        transcript = outcome["transcript"]
        answer = outcome["answer"]
        transcript_ok = groups_present(transcript, item["transcript_groups"])
        answer_ok = groups_present(answer, item["answer_groups"])
        ok = bool(transcript_ok and answer_ok and outcome["audio_chunks"] > 0 and outcome["completed"])
        if ok:
            passed += 1
        results.append({
            "id": item["id"],
            "question": item["question"],
            "passed": ok,
            "transcript": transcript,
            "answer": answer,
            "transcript_ok": transcript_ok,
            "answer_ok": answer_ok,
            "missing_transcript_groups": missing_groups(transcript, item["transcript_groups"]),
            "missing_answer_groups": missing_groups(answer, item["answer_groups"]),
            "audio_chunks": outcome["audio_chunks"],
            "completed": outcome["completed"],
            "first_audio_ms": outcome["first_audio_ms"],
            "total_ms": outcome["total_ms"],
            "error": outcome["error"],
        })
        print("%-6s %-4s 首音频 %-6s 分片 %-3s %s"
              % (item["id"], "PASS" if ok else "FAIL",
                 outcome["first_audio_ms"], outcome["audio_chunks"], answer[:48]))

    summary = {
        "total": len(questions),
        "passed": passed,
        "pass_rate": round(passed / len(questions), 3) if questions else 0.0,
    }
    payload = {"summary": summary, "results": results}
    print(json.dumps(summary, ensure_ascii=False))
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print("report written to %s" % out_path)
    return 0 if summary["pass_rate"] == 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
