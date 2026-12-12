from __future__ import annotations

import argparse
import asyncio
import base64
import json
import statistics
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import websockets


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * ratio))
    return round(ordered[index], 1)


def load_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        sample_width = wav.getsampwidth()
        sample_rate = wav.getframerate()
        frames = wav.getnframes()
        raw = wav.readframes(frames)
    if channels != 1:
        raise SystemExit(f"expected mono WAV, got {channels} channels: {path}")
    if sample_width != 2:
        raise SystemExit(f"expected 16-bit PCM WAV, got {sample_width * 8}-bit: {path}")
    if sample_rate != 16000:
        raise SystemExit(f"expected 16 kHz WAV, got {sample_rate} Hz: {path}")
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if audio.size == 0:
        raise SystemExit(f"WAV contains no audio frames: {path}")
    return audio, sample_rate


async def receive_initial_messages(websocket: Any) -> list[str]:
    message_types: list[str] = []
    for _ in range(12):
        message = json.loads(await asyncio.wait_for(websocket.recv(), 15))
        message_type = str(message.get("type") or "")
        message_types.append(message_type)
        if message_type == "control" and message.get("text") == "start-mic":
            return message_types
    return message_types


async def run_once(
    *,
    url: str,
    audio: np.ndarray,
    sample_rate: int,
    position: int,
    chunk_ms: int,
    timeout: float,
    retries: int,
    retry_base: float,
    save_first_audio: Path | None,
) -> dict[str, Any]:
    last_error = ""
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for attempt in range(retries + 1):
        try:
            async with websockets.connect(
                url,
                max_size=None,
                open_timeout=15,
                close_timeout=5,
            ) as websocket:
                initial_types = await receive_initial_messages(websocket)
                started = time.perf_counter()
                chunk_samples = max(1, int(sample_rate * chunk_ms / 1000))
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
                submitted = time.perf_counter()
                deadline = time.monotonic() + timeout
                transcript = ""
                display_text = ""
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(
                            f"no playable audio within {timeout:.0f}s"
                        )
                    message = json.loads(
                        await asyncio.wait_for(websocket.recv(), remaining)
                    )
                    message_type = message.get("type")
                    if message_type == "user-input-transcription":
                        transcript = str(message.get("text") or "")
                    elif message_type == "full-text":
                        display_text = str(message.get("text") or "")
                    elif message_type == "error":
                        raise RuntimeError(str(message.get("message") or "server error"))
                    elif message_type == "audio":
                        payload = message.get("audio")
                        if not payload:
                            continue
                        audio_bytes = base64.b64decode(payload)
                        if len(audio_bytes) < 44:
                            continue
                        if audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
                            continue
                        received = time.perf_counter()
                        first_audio_ms = round(
                            (received - started) * 1000,
                            1,
                        )
                        first_audio_after_submit_ms = round(
                            (received - submitted) * 1000,
                            1,
                        )
                        if save_first_audio:
                            save_first_audio.parent.mkdir(parents=True, exist_ok=True)
                            save_first_audio.write_bytes(audio_bytes)
                        return {
                            "ok": True,
                            "attempts": attempt + 1,
                            "transcript": transcript,
                            "display_text": display_text,
                            "first_audio_ms": first_audio_ms,
                            "first_audio_after_submit_ms": first_audio_after_submit_ms,
                            "audio_bytes": len(audio_bytes),
                            "initial_message_types": initial_types,
                            "started_at": started_at,
                        }
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                wait = min(retry_base * (2**attempt), 30.0)
                print(
                    f"  retry {attempt + 1}/{retries} for run {position}: "
                    f"{last_error}; wait {wait:.0f}s"
                )
                await asyncio.sleep(wait)
    return {
        "ok": False,
        "attempts": retries + 1,
        "error": last_error or "unknown error",
        "first_audio_ms": None,
        "first_audio_after_submit_ms": None,
        "started_at": started_at,
    }


async def wait_for_gateway_ready(gateway: str, wait_seconds: float) -> bool:
    """正式测速前确认网关已就绪（方案 09 §5.5）。

    健康检查不通过时不要接受正式测速：上游预热未完成时，第一轮会把冷启动
    长尾算进成绩；网关不可达时，测速只会得到无意义的失败。
    """
    import json
    import urllib.error
    import urllib.request

    deadline = time.monotonic() + max(0.0, wait_seconds)
    last_error = ""
    while True:
        try:
            with urllib.request.urlopen(f"{gateway}/api/health", timeout=5) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("upstream_warmup"):
                print(f"[health] gateway ready, upstream warmed up: {payload}")
                return True
            last_error = f"upstream_warmup={payload.get('upstream_warmup')}"
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        if time.monotonic() >= deadline:
            print(f"[health] gateway not ready after {wait_seconds:.0f}s: {last_error}")
            return False
        time.sleep(1.0)


async def run(args: argparse.Namespace) -> int:
    if not args.skip_health_check:
        if not await wait_for_gateway_ready(args.gateway, args.warmup_wait):
            print("网关健康检查未通过，按方案 09 §5.5 不接受正式测速。")
            return 2
    audio_path = Path(args.audio)
    audio, sample_rate = load_wav(audio_path)
    results: list[dict[str, Any]] = []
    results_dir = Path(args.output).parent
    output_stem = Path(args.output).stem
    if args.save_first_audio:
        if output_stem.startswith("avatar-latency-"):
            variant = output_stem.removeprefix("avatar-latency-")
            first_audio_name = f"avatar-first-audio-{variant}.wav"
        else:
            first_audio_name = "avatar-first-audio.wav"
        save_first_audio = results_dir / first_audio_name
    else:
        save_first_audio = None

    for warmup in range(args.warmup):
        print(f"[warmup {warmup + 1}/{args.warmup}]")
        result = await run_once(
            url=args.url,
            audio=audio,
            sample_rate=sample_rate,
            position=0,
            chunk_ms=args.chunk_ms,
            timeout=args.timeout,
            retries=args.retries,
            retry_base=args.retry_base,
            save_first_audio=save_first_audio,
        )
        print(
            "  warmup "
            + (f"{result['first_audio_ms']} ms" if result["ok"] else f"FAIL {result['error']}")
        )
        await asyncio.sleep(args.delay)

    for position in range(1, args.runs + 1):
        result = await run_once(
            url=args.url,
            audio=audio,
            sample_rate=sample_rate,
            position=position,
            chunk_ms=args.chunk_ms,
            timeout=args.timeout,
            retries=args.retries,
            retry_base=args.retry_base,
            save_first_audio=save_first_audio,
        )
        result["run"] = position
        results.append(result)
        print(
            f"[{position:02d}/{args.runs:02d}] "
            + (
                f"{result['first_audio_ms']} ms "
                f"(after submit {result['first_audio_after_submit_ms']} ms, "
                f"transcript={result['transcript']!r})"
                if result["ok"]
                else f"FAIL {result['error']}"
            )
        )
        if position < args.runs:
            await asyncio.sleep(args.delay)

    samples = [
        float(item["first_audio_ms"])
        for item in results
        if item["ok"] and item["first_audio_ms"] is not None
    ]
    after_submit_samples = [
        float(item["first_audio_after_submit_ms"])
        for item in results
        if item["ok"] and item["first_audio_after_submit_ms"] is not None
    ]
    success = len(samples)
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "url": args.url,
        "audio": str(audio_path.resolve()),
        "audio_duration_ms": round(audio.size / sample_rate * 1000, 1),
        "runs": args.runs,
        "warmup_runs": args.warmup,
        "success": success,
        "failed": args.runs - success,
        "success_rate": round(success / args.runs, 4) if args.runs else 0.0,
        "first_audio_ms": {
            "p50": percentile(samples, 0.50),
            "p95": percentile(samples, 0.95),
            "max": round(max(samples), 1) if samples else 0.0,
            "mean": round(statistics.fmean(samples), 1) if samples else 0.0,
        },
        "first_audio_after_submit_ms": {
            "p50": percentile(after_submit_samples, 0.50),
            "p95": percentile(after_submit_samples, 0.95),
            "max": round(max(after_submit_samples), 1)
            if after_submit_samples
            else 0.0,
            "mean": round(statistics.fmean(after_submit_samples), 1)
            if after_submit_samples
            else 0.0,
        },
        "target_ms": args.target_ms,
        "meets_target": success == args.runs
        and percentile(samples, 0.95) < args.target_ms,
        "chain_profile": args.chain_profile,
        "chain": {
            "guide": [
                "browser WAV chunks",
                "digital-human WebSocket mic-audio-data",
                "guide /api/chat/audio/stream",
                "SSE PCM chunks -> batched WAV payloads",
                "digital-human WebSocket audio payload",
            ],
            "legacy": [
                "browser WAV chunks",
                "digital-human WebSocket mic-audio-data",
                "omni_asr /api/transcribe",
                "POST /v1/chat/completions",
                "edge TTS",
                "WebSocket audio payload",
            ],
        }[args.chain_profile],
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
    return 0 if summary["meets_target"] else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure digital-human avatar first-audio latency over the real WebSocket chain."
    )
    parser.add_argument("--url", default="ws://127.0.0.1:12393/client-ws")
    parser.add_argument(
        "--gateway",
        default="http://127.0.0.1:8000",
        help="网关健康检查地址，用于正式测速前的就绪守卫。",
    )
    parser.add_argument(
        "--warmup-wait",
        type=float,
        default=30.0,
        help="等待网关上游预热完成的秒数。",
    )
    parser.add_argument(
        "--skip-health-check",
        action="store_true",
        help="跳过测速前的网关健康检查（仅排障时使用）。",
    )
    parser.add_argument("--audio", required=True, help="16 kHz mono 16-bit PCM WAV")
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--chunk-ms", type=int, default=200)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--target-ms", type=float, default=5000.0)
    parser.add_argument("--delay", type=float, default=1.5)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--retry-base", type=float, default=3.0)
    parser.add_argument("--save-first-audio", action="store_true")
    parser.add_argument(
        "--chain-profile",
        choices=("guide", "legacy"),
        default="guide",
        help="Label the active audio chain in the report.",
    )
    parser.add_argument(
        "--output",
        default=str(
            Path(__file__).resolve().parents[2]
            / "scenic-guide"
            / "eval"
            / "reports"
            / "avatar-latency-real.json"
        ),
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
