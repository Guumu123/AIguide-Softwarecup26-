from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from pathlib import Path

import edge_tts
import imageio_ffmpeg


async def synthesize(
    *,
    text: str,
    voice: str,
    output_dir: Path,
    item_id: str,
    force: bool,
) -> None:
    wav_path = output_dir / f"{item_id}.wav"
    if wav_path.exists() and not force:
        print(f"[skip] {wav_path}")
        return
    mp3_path = output_dir / f"{item_id}.mp3"
    await edge_tts.Communicate(text, voice).save(str(mp3_path))
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(mp3_path),
            "-ar",
            "16000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ],
        check=True,
    )
    print(f"[ready] {wav_path}")


async def run(args: argparse.Namespace) -> int:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    for item in manifest:
        await synthesize(
            text=item["question"],
            voice=args.voice,
            output_dir=output_dir,
            item_id=item["id"],
            force=args.force,
        )
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate 16 kHz question WAVs for voice regression."
    )
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--voice", default="zh-CN-XiaoxiaoNeural")
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
