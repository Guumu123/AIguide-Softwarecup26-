from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * ratio))
    return round(ordered[index], 1)


async def run_once(
    client: httpx.AsyncClient,
    base_url: str,
    wav: bytes,
    question: str | None,
    position: int,
) -> dict[str, Any]:
    started = time.perf_counter()
    data = {
        "session_id": f"latency-{uuid.uuid4().hex[:10]}",
        "turn_id": f"latency-turn-{position}",
    }
    if question:
        data["text"] = question
    async with client.stream(
        "POST",
        f"{base_url.rstrip('/')}/api/chat/audio/stream",
        files={"audio": ("question.wav", wav, "audio/wav")},
        data=data,
    ) as response:
        if response.status_code != 200:
            body = (await response.aread()).decode("utf-8", errors="replace")
            return {
                "ok": False,
                "error": f"HTTP {response.status_code}: {body[:300]}",
                "first_audio_ms": None,
            }
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            if event.get("type") == "audio.chunk":
                return {
                    "ok": True,
                    "first_audio_ms": round((time.perf_counter() - started) * 1000, 1),
                    "turn_id": event.get("turn_id"),
                }
            if event.get("type") == "error":
                return {
                    "ok": False,
                    "error": event.get("message") or event.get("code"),
                    "first_audio_ms": None,
                }
        return {
            "ok": False,
            "error": "stream ended without audio.chunk",
            "first_audio_ms": None,
        }


async def run(args: argparse.Namespace) -> int:
    wav = Path(args.audio).read_bytes()
    results: list[dict[str, Any]] = []
    timeout = httpx.Timeout(args.timeout, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for position in range(1, args.runs + 1):
            result = await run_once(
                client,
                args.base_url,
                wav,
                args.text,
                position,
            )
            results.append(result)
            print(
                f"[{position:02d}/{args.runs:02d}] "
                + (
                    f"{result['first_audio_ms']} ms"
                    if result["ok"]
                    else f"FAIL {result['error']}"
                )
            )

    samples = [
        float(item["first_audio_ms"])
        for item in results
        if item["ok"] and item["first_audio_ms"] is not None
    ]
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_url": args.base_url,
        "audio": str(Path(args.audio).resolve()),
        "runs": args.runs,
        "success": len(samples),
        "failed": args.runs - len(samples),
        "first_audio_ms": {
            "p50": percentile(samples, 0.50),
            "p95": percentile(samples, 0.95),
            "max": round(max(samples), 1) if samples else 0.0,
            "mean": round(statistics.fmean(samples), 1) if samples else 0.0,
        },
        "target_ms": args.target_ms,
        "meets_target": bool(samples)
        and percentile(samples, 0.95) < args.target_ms
        and len(samples) >= args.runs,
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
        description="Measure end-to-end first-audio latency through the SSE voice endpoint."
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--audio", required=True, help="16 kHz mono WAV question")
    parser.add_argument(
        "--text",
        default=None,
        help="Optional known transcript for smoke tests; omit for real end-to-end timing.",
    )
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--target-ms", type=float, default=5000.0)
    parser.add_argument(
        "--output",
        default=str(
            Path(__file__).with_name("reports")
            / f"latency-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        ),
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
