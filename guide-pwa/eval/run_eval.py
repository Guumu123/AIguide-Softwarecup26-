from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


RETRY_STATUS = {429, 500, 502, 503, 504}


def normalize(text: str) -> str:
    normalized = (
        text.lower()
        .replace("：", ":")
        .replace("，", "")
        .replace(",", "")
        .replace("。", "")
        .replace(" ", "")
        .replace("\n", "")
    )
    normalized = normalized.replace("㎡", "平方米").replace("m²", "平方米")

    def expand_wan(match: re.Match[str]) -> str:
        value = float(match.group(1)) * 10000
        number = int(value) if value.is_integer() else value
        return f"{number}平方米"

    def canonical_area(match: re.Match[str]) -> str:
        value = float(match.group(1))
        number = int(value) if value.is_integer() else value
        return f"{number}平方米"

    normalized = re.sub(
        r"(\d+(?:\.\d+)?)万平方米",
        expand_wan,
        normalized,
    )
    normalized = re.sub(
        r"(\d+(?:\.\d+)?)平方米",
        canonical_area,
        normalized,
    )
    return normalized


def judge(answer: str, groups: list[list[str]]) -> tuple[bool, list[str]]:
    normalized = normalize(answer)
    missing: list[str] = []
    for alternatives in groups:
        if not any(normalize(item) in normalized for item in alternatives):
            missing.append(" / ".join(alternatives))
    return not missing, missing


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * ratio))
    return round(ordered[index], 1)


def load_questions(path: Path, limit: int | None) -> list[dict[str, Any]]:
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return rows[:limit] if limit else rows


async def post_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    json: dict[str, Any],
    retries: int,
    retry_base: float,
) -> httpx.Response:
    for attempt in range(retries + 1):
        response = await client.post(url, json=json)
        if response.status_code not in RETRY_STATUS or attempt >= retries:
            return response
        retry_after = response.headers.get("retry-after")
        try:
            wait = float(retry_after) if retry_after else retry_base * (2**attempt)
        except ValueError:
            wait = retry_base * (2**attempt)
        wait = min(wait, 90.0)
        print(
            f"  retry {attempt + 1}/{retries}: HTTP {response.status_code}, "
            f"wait {wait:.0f}s"
        )
        await asyncio.sleep(wait)
    return response


async def run(args: argparse.Namespace) -> int:
    questions = load_questions(Path(args.questions), args.limit)
    session_id = f"eval-{uuid.uuid4().hex[:12]}"
    results: list[dict[str, Any]] = []
    latency: list[float] = []
    by_category: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "correct": 0})

    timeout = httpx.Timeout(args.timeout, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for position, item in enumerate(questions, start=1):
            started = time.perf_counter()
            turn_id = f"{session_id}-{position:03d}"
            try:
                response = await post_with_retry(
                    client,
                    f"{args.base_url.rstrip('/')}/api/chat",
                    json={
                        "session_id": session_id,
                        "turn_id": turn_id,
                        "text": item["question"],
                        "scenic_area": "灵山胜境",
                    },
                    retries=args.retries,
                    retry_base=args.retry_base,
                )
                elapsed_ms = (time.perf_counter() - started) * 1000
                latency.append(elapsed_ms)
                if response.status_code != 200:
                    correct = False
                    answer = ""
                    reason = f"HTTP {response.status_code}: {response.text[:300]}"
                    citations = []
                else:
                    body = response.json()
                    answer = body.get("answer", "")
                    citations = body.get("citations", [])
                    correct, missing = judge(answer, item["expected_groups"])
                    reason = "命中全部关键事实" if correct else f"缺少：{', '.join(missing)}"
            except httpx.HTTPError as exc:
                elapsed_ms = (time.perf_counter() - started) * 1000
                answer = ""
                citations = []
                correct = False
                reason = f"请求失败：{exc}"

            by_category[item["category"]]["total"] += 1
            by_category[item["category"]]["correct"] += int(correct)
            results.append(
                {
                    **item,
                    "answer": answer,
                    "citations": citations,
                    "correct": correct,
                    "reason": reason,
                    "latency_ms": round(elapsed_ms, 1),
                }
            )
            print(
                f"[{position:03d}/{len(questions):03d}] "
                f"{'PASS' if correct else 'FAIL'} {item['id']} {item['question']}"
            )
            if position < len(questions):
                await asyncio.sleep(args.delay)

    total = len(results)
    correct_count = sum(int(item["correct"]) for item in results)
    accuracy = correct_count / total if total else 0.0
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_url": args.base_url,
        "total": total,
        "correct": correct_count,
        "accuracy": round(accuracy, 4),
        "pass_threshold": args.fail_under,
        "text_latency_ms": {
            "p50": percentile(latency, 0.50),
            "p95": percentile(latency, 0.95),
            "max": round(max(latency), 1) if latency else 0.0,
        },
        "categories": {
            category: {
                **counts,
                "accuracy": round(counts["correct"] / counts["total"], 4)
                if counts["total"]
                else 0,
            }
            for category, counts in sorted(by_category.items())
        },
    }
    output = {
        "summary": summary,
        "results": results,
    }
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"report written to {output_path}")
    return 0 if accuracy >= args.fail_under else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the scenic-area fact evaluation against the live gateway."
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--questions",
        default=str(Path(__file__).with_name("questions.jsonl")),
    )
    parser.add_argument(
        "--output",
        default=str(
            Path(__file__).with_name("reports")
            / f"eval-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        ),
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=90.0)
    parser.add_argument("--fail-under", type=float, default=0.90)
    parser.add_argument(
        "--delay",
        type=float,
        default=2.0,
        help="Seconds to wait between questions; avoids bursting into provider rate limits.",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=4,
        help="Retries for HTTP 429/5xx before recording a failed question.",
    )
    parser.add_argument(
        "--retry-base",
        type=float,
        default=10.0,
        help="Initial exponential-backoff seconds for retryable HTTP errors.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
