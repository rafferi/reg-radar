"""Serve the recording build and a checked, read-only scenario on localhost."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import unquote, urlsplit
from webbrowser import open as open_browser

ROOT = Path(__file__).resolve().parent
TYPES = {".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml"}


def create_handler(dist: Path, snapshot: bytes) -> type[BaseHTTPRequestHandler]:
    index = (dist / "index.html").read_bytes()

    class DemoHandler(BaseHTTPRequestHandler):
        def send_content(self, body: bytes, content_type: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = unquote(urlsplit(self.path).path)
            if path == "/api/saved-scenario":
                self.send_content(snapshot, "application/json")
            elif path in ("/", "/regulations") or path.startswith("/publication/"):
                self.send_content(index, "text/html; charset=utf-8")
            elif path.startswith("/assets/"):
                assets = (dist / "assets").resolve()
                filename = (dist / path.lstrip("/")).resolve()
                if filename.is_relative_to(assets) and filename.is_file():
                    self.send_content(filename.read_bytes(), TYPES.get(filename.suffix, "application/octet-stream"))
                else:
                    self.send_error(404)
            else:
                self.send_error(404)

    return DemoHandler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--open", action=argparse.BooleanOptionalAction, default=False)
    args = parser.parse_args()
    snapshot = (ROOT / "saved-scenario.json").read_bytes()
    handler = create_handler(args.dist.resolve(), snapshot)

    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(url, flush=True)
        if args.open:
            Thread(target=open_browser, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
