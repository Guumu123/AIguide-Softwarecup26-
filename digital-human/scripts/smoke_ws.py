from __future__ import annotations

import argparse
import asyncio
import json
import time

import websockets


async def run(url: str, text: str) -> None:
    async with websockets.connect(url, max_size=None) as websocket:
        for _ in range(4):
            message = json.loads(await asyncio.wait_for(websocket.recv(), 10))
            print("recv", message.get("type"))

        await websocket.send(json.dumps({"type": "text-input", "text": text}))
        deadline = time.monotonic() + 60
        audio_count = 0
        while time.monotonic() < deadline:
            message = json.loads(
                await asyncio.wait_for(websocket.recv(), deadline - time.monotonic())
            )
            message_type = message.get("type")
            if message_type == "audio":
                audio_count += 1
                audio = message.get("audio")
                print(
                    "recv audio",
                    audio_count,
                    f"bytes={len(audio) if audio else 0}",
                )
                if audio:
                    break
            elif message_type == "full-text":
                print("recv full-text", message.get("text", "")[:160])
            elif message_type == "error":
                raise RuntimeError(message.get("message"))
            else:
                print("recv", message_type)

        if audio_count == 0:
            raise RuntimeError("No audio payload received")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:12393/client-ws")
    parser.add_argument("--text", default="灵山大佛通高多少米？")
    args = parser.parse_args()
    asyncio.run(run(args.url, args.text))


if __name__ == "__main__":
    main()
