from __future__ import annotations

import argparse
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


class ScreenshotHandler(BaseHTTPRequestHandler):
    output_dir = Path(".")

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        name = parse_qs(urlparse(self.path).query).get("name", ["screen"])[0]
        safe_name = re.sub(r"[^0-9A-Za-z_.-]+", "-", name)
        if not safe_name.lower().endswith(".png"):
            safe_name += ".png"
        path = self.output_dir / safe_name
        path.write_bytes(body)
        self.send_response(201)
        self._cors()
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(str(path.resolve()).encode("utf-8"))

    def log_message(self, format: str, *args: object) -> None:
        print(format % args, flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--output-dir", required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    ScreenshotHandler.output_dir = output_dir.resolve()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), ScreenshotHandler)
    print(f"Screenshot receiver listening on {args.port}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
