from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import websockets


def load_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as audio:
        if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            raise SystemExit(f"expected mono 16-bit WAV: {path}")
        if audio.getframerate() != 16000:
            raise SystemExit(f"expected 16 kHz WAV: {path}")
        raw = audio.readframes(audio.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return samples, 16000


def merge_wav_chunks(chunks: list[bytes]) -> bytes:
    if not chunks:
        return b""
    output = io.BytesIO()
    parameters = None
    frames: list[bytes] = []
    for chunk in chunks:
        with wave.open(io.BytesIO(chunk), "rb") as source:
            current = source.getparams()
            if parameters is None:
                parameters = current
            elif (
                current.nchannels,
                current.sampwidth,
                current.framerate,
                current.comptype,
            ) != (
                parameters.nchannels,
                parameters.sampwidth,
                parameters.framerate,
                parameters.comptype,
            ):
                raise ValueError("TTS WAV chunks use inconsistent audio formats")
            frames.append(source.readframes(source.getnframes()))
    assert parameters is not None
    with wave.open(output, "wb") as target:
        target.setparams((
            parameters.nchannels,
            parameters.sampwidth,
            parameters.framerate,
            0,
            parameters.comptype,
            parameters.compname,
        ))
        target.writeframes(b"".join(frames))
    return output.getvalue()


def normalized(text: str) -> str:
    return (
        text.replace("，", "")
        .replace("。", "")
        .replace("？", "")
        .replace("?", "")
        .replace(" ", "")
        .replace("：", ":")
    )


def match_groups(text: str, groups: list[list[str]]) -> tuple[bool, list[str]]:
    normalized_text = normalized(text)
    missing: list[str] = []
    for group in groups:
        if not any(normalized(item) in normalized_text for item in group):
            missing.append("|".join(group))
    return not missing, missing


async def receive_initial_messages(websocket: Any) -> list[str]:
    message_types: list[str] = []
    for _ in range(12):
        message = json.loads(await asyncio.wait_for(websocket.recv(), 15))
        message_type = str(message.get("type") or "")
        message_types.append(message_type)
        if message_type == "control" and message.get("text") == "start-mic":
            return message_types
    return message_types


async def run_question(
    *,
    url: str,
    item: dict[str, Any],
    audio_path: Path,
    timeout: float,
    chunks_dir: Path,
) -> dict[str, Any]:
    audio, sample_rate = load_wav(audio_path)
    chunk_samples = round(sample_rate * 0.2)
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    transcript = ""
    answer = ""
    audio_chunks: list[bytes] = []
    first_audio_ms = None
    error = ""
    started = 0.0

    try:
        async with websockets.connect(
            url,
            max_size=None,
            open_timeout=15,
            close_timeout=5,
        ) as websocket:
            initial = await receive_initial_messages(websocket)
            started = time.perf_counter()
            for offset in range(0, audio.size, chunk_samples):
                await websocket.send(
                    json.dumps(
                        {
                            "type": "mic-audio-data",
                            "audio": audio[offset : offset + chunk_samples].tolist(),
                        }
                    )
                )
            await websocket.send(json.dumps({"type": "mic-audio-end"}))

            deadline = time.monotonic() + timeout
            synthesis_complete = False
            while time.monotonic() < deadline:
                remaining = deadline - time.monotonic()
                message = json.loads(
                    await asyncio.wait_for(websocket.recv(), remaining)
                )
                message_type = message.get("type")
                if message_type == "user-input-transcription":
                    transcript = str(message.get("text") or "").strip()
                elif message_type == "full-text":
                    text = str(message.get("text") or "").strip()
                    if text and text not in {"Thinking...", "Connection established"}:
                        answer = text
                elif message_type == "audio":
                    payload = message.get("audio")
                    if not payload:
                        continue
                    chunk = base64.b64decode(payload)
                    if len(chunk) < 44 or chunk[:4] != b"RIFF":
                        continue
                    audio_chunks.append(chunk)
                    if first_audio_ms is None:
                        first_audio_ms = round(
                            (time.perf_counter() - started) * 1000,
                            1,
                        )
                elif message_type == "backend-synth-complete":
                    synthesis_complete = True
                    await websocket.send(
                        json.dumps({"type": "frontend-playback-complete"})
                    )
                elif message_type == "control" and message.get(
                    "text"
                ) == "conversation-chain-end":
                    break
                elif message_type == "error":
                    error = str(message.get("message") or "server error")
                    break

        transcription_ok, transcription_missing = match_groups(
            transcript,
            item.get("transcript_groups", []),
        )
        answer_ok, answer_missing = match_groups(
            answer,
            item.get("answer_groups", []),
        )
        combined_audio = merge_wav_chunks(audio_chunks)
        received_audio_bytes = sum(len(chunk) for chunk in audio_chunks)
        if audio_chunks:
            chunks_dir.mkdir(parents=True, exist_ok=True)
            (chunks_dir / f"{item['id']}.wav").write_bytes(combined_audio)
        return {
            "id": item["id"],
            "question": item["question"],
            "source_fact": item.get("source_fact", ""),
            "ok": bool(
                transcript
                and answer
                and audio_chunks
                and transcription_ok
                and answer_ok
                and synthesis_complete
                and not error
            ),
            "transcript": transcript,
            "transcription_ok": transcription_ok,
            "transcription_missing": transcription_missing,
            "answer": answer,
            "answer_ok": answer_ok,
            "answer_missing": answer_missing,
            "first_audio_ms": first_audio_ms,
            "audio_chunks": len(audio_chunks),
            "audio_bytes": received_audio_bytes,
            "synthesis_complete": synthesis_complete,
            "error": error,
            "started_at": started_at,
            "initial_message_types": initial,
        }
    except Exception as exc:
        return {
            "id": item["id"],
            "question": item["question"],
            "source_fact": item.get("source_fact", ""),
            "ok": False,
            "transcript": transcript,
            "answer": answer,
            "first_audio_ms": first_audio_ms,
            "audio_chunks": len(audio_chunks),
            "error": f"{type(exc).__name__}: {exc}",
            "started_at": started_at,
        }


async def run(args: argparse.Namespace) -> int:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []
    chunks_dir = Path(args.output).parent / "voice-regression-audio"
    for index, item in enumerate(manifest, start=1):
        audio_path = Path(args.audio_dir) / f"{item['id']}.wav"
        print(f"[{index:02}/{len(manifest):02}] {item['id']} {item['question']}")
        result = await run_question(
            url=args.url,
            item=item,
            audio_path=audio_path,
            timeout=args.timeout,
            chunks_dir=chunks_dir,
        )
        results.append(result)
        status = "PASS" if result["ok"] else "FAIL"
        print(
            f"  {status} transcript={result.get('transcript')!r} "
            f"first_audio={result.get('first_audio_ms')} ms "
            f"audio_chunks={result.get('audio_chunks')} "
            f"error={result.get('error')!r}"
        )
        if index < len(manifest):
            await asyncio.sleep(args.delay)

    passed = sum(1 for item in results if item["ok"])
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "url": args.url,
        "runs": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "pass_rate": round(passed / len(results), 4) if results else 0.0,
    }
    output = {"summary": summary, "results": results}
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"report written to {output_path}")
    return 0 if passed == len(results) else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run ten voice questions through digital-human and check key facts."
    )
    parser.add_argument("--url", default="ws://127.0.0.1:12393/client-ws")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--audio-dir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--delay", type=float, default=1.5)
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
