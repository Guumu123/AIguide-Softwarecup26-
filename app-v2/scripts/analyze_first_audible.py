from __future__ import annotations

import argparse
import json
import statistics
import wave
from pathlib import Path
from typing import Any

import numpy as np


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * ratio))
    return round(ordered[index], 1)


def read_pcm(path: Path) -> tuple[np.ndarray, int, int]:
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        sample_rate = wav.getframerate()
        raw = wav.readframes(wav.getnframes())
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)
    return pcm, sample_rate, channels


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Locate browser first audible onset in a loopback recording."
    )
    parser.add_argument("--audio", required=True)
    parser.add_argument("--metadata", required=True)
    parser.add_argument("--trials", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--threshold", type=float, default=0.004)
    parser.add_argument("--sustain-blocks", type=int, default=3)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    metadata = json.loads(Path(args.metadata).read_text(encoding="utf-8"))
    trial_payload = json.loads(Path(args.trials).read_text(encoding="utf-8"))
    trials = trial_payload["trials"]
    block_ms = float(metadata["block_ms"])
    started_at_ms = float(metadata["started_at_ms"])
    source = trial_payload.get("measurement_source", "text_input")
    packet_data = b""
    packets: list[dict[str, Any]] = []
    if metadata.get("packet_file") and metadata.get("packets"):
        packet_data = Path(metadata["packet_file"]).read_bytes()
        packets = metadata["packets"]
        sample_rate = int(metadata["samplerate"])
        channels = int(metadata["channels"])
    else:
        pcm, sample_rate, channels = read_pcm(Path(args.audio))
        block_samples = round(sample_rate * block_ms / 1000)
        block_count = round(len(pcm) / block_samples)

    results: list[dict[str, Any]] = []
    for trial in trials:
        submitted_at_ms = float(trial["action_finished_at_ms"])
        deadline_ms = submitted_at_ms + 15000
        candidate = None
        blocks: list[tuple[float, int, np.ndarray]] = []
        if packets:
            for block_index, packet in enumerate(packets):
                arrival_ms = float(packet["arrival_ms"])
                offset = int(packet["offset"])
                length = int(packet["length"])
                raw = np.frombuffer(
                    packet_data[offset : offset + length],
                    dtype=np.int16,
                ).astype(np.float32) / 32768.0
                if channels > 1:
                    raw = raw.reshape(-1, channels).mean(axis=1)
                frame_ms = raw.size / sample_rate * 1000
                block_start_ms = arrival_ms - frame_ms
                blocks.append((block_start_ms, block_index, raw))
        else:
            for block_index in range(block_count):
                block_start_ms = started_at_ms + block_index * block_ms
                start = block_index * block_samples
                block = pcm[start : start + block_samples]
                blocks.append((block_start_ms, block_index, block))

        for list_index, (block_start_ms, source_index, block) in enumerate(blocks):
            block_end_ms = block_start_ms + block_ms
            if block_end_ms <= submitted_at_ms:
                continue
            if block_start_ms > deadline_ms:
                break
            if block.size == 0:
                continue
            if float(np.sqrt(np.mean(block * block))) < args.threshold:
                continue
            sustaining = True
            for offset in range(1, args.sustain_blocks):
                next_index = list_index + offset
                if next_index >= len(blocks):
                    sustaining = False
                    break
                next_block = blocks[next_index][2]
                if (
                    next_block.size == 0
                    or float(np.sqrt(np.mean(next_block * next_block)))
                    < args.threshold
                ):
                    sustaining = False
                    break
            if sustaining:
                candidate = (list_index, source_index, block_start_ms, block)
                break

        if candidate is None:
            results.append(
                {
                    **trial,
                    "first_audible_ms": None,
                    "detected": False,
                }
            )
            print(f"[{trial.get('run', '?'):>02}] FAIL no audible onset")
            continue

        block_index, source_index, block_start_ms, block = candidate
        absolute = np.abs(block)
        over_threshold = np.flatnonzero(absolute >= args.threshold)
        first_sample = int(over_threshold[0]) if over_threshold.size else 0
        onset_ms = block_start_ms + first_sample / sample_rate * 1000
        first_audible_ms = round(onset_ms - submitted_at_ms, 1)
        result = {
            **trial,
            "first_audible_ms": first_audible_ms,
            "detected": True,
            "onset_audio_offset_ms": round(
                (onset_ms - started_at_ms), 1
            ),
            "onset_block": block_index,
            "onset_source_index": source_index,
        }
        results.append(result)
        print(
            f"[{trial.get('run', '?'):>02}] {first_audible_ms:.1f} ms "
            f"({trial.get('question', '')!r})"
        )

    samples = [
        float(item["first_audible_ms"])
        for item in results
        if item.get("detected") and item["first_audible_ms"] is not None
    ]
    summary = {
        "measurement_source": source,
        "audio": str(Path(args.audio).resolve()),
        "threshold": args.threshold,
        "sustain_blocks": args.sustain_blocks,
        "runs": len(results),
        "success": len(samples),
        "failed": len(results) - len(samples),
        "p50": percentile(samples, 0.50),
        "p95": percentile(samples, 0.95),
        "max": round(max(samples), 1) if samples else 0.0,
        "mean": round(statistics.fmean(samples), 1) if samples else 0.0,
        "meets_5000_ms": len(samples) == len(results)
        and percentile(samples, 0.95) < 5000,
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
    return 0 if summary["meets_5000_ms"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
