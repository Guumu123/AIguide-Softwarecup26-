from __future__ import annotations

import argparse
import asyncio
import json
import time
import wave
from pathlib import Path

import numpy as np
import websockets


async def run(url: str, audio_path: Path) -> None:
    with wave.open(str(audio_path), "rb") as wav:
        raw = wav.readframes(wav.getnframes())
        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

    async with websockets.connect(url, max_size=None) as websocket:
        for _ in range(4):
            message = json.loads(await asyncio.wait_for(websocket.recv(), 10))
            print("recv", message.get("type"))

        await websocket.send(
            json.dumps(
                {
                    "type": "mic-audio-data",
                    "audio": audio.tolist(),
                }
            )
        )
        await websocket.send(json.dumps({"type": "mic-audio-end"}))

        deadline = time.monotonic() + 90
        transcript = ""
        audio_count = 0
        max_audio_bytes = 0
        while time.monotonic() < deadline:
            message = json.loads(
                await asyncio.wait_for(websocket.recv(), deadline - time.monotonic())
            )
            message_type = message.get("type")
            if message_type == "user-input-transcription":
                transcript = message.get("text", "")
                print("transcript", transcript)
            elif message_type == "audio":
                audio_count += 1
                payload = message.get("audio")
                payload_bytes = len(payload) if payload else 0
                max_audio_bytes = max(max_audio_bytes, payload_bytes)
                print(
                    "recv audio",
                    audio_count,
                    f"bytes={payload_bytes}",
                )
                if payload_bytes > 0:
                    break
            elif message_type == "full-text":
                print("recv full-text", message.get("text", "")[:160])
            elif message_type == "error":
                raise RuntimeError(message.get("message"))
            else:
                print("recv", message_type)

        if not transcript:
            raise RuntimeError("No transcription received")
        if max_audio_bytes == 0:
            raise RuntimeError("No non-empty audio payload received")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:12393/client-ws")
    parser.add_argument("--audio", required=True)
    args = parser.parse_args()
    asyncio.run(run(args.url, Path(args.audio)))


if __name__ == "__main__":
    main()
